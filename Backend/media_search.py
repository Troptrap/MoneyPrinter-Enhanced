"""Unified stock-media search for the storyboard flow.

Normalizes Pexels/Pixabay/Unsplash/Flickr responses into one candidate
shape, deduplicates and ranks them (see scenes.rank_candidates).
The fetch function and API keys are injected, so tests can run with
simulated responses and no keys.
"""

import json
import os
import re
import threading
import time
from urllib.parse import quote_plus

import scenes

_cache = {}
_cache_at = {}
_cache_path = None
_cache_lock = threading.Lock()
_CACHE_TTL = 7 * 24 * 3600

# Per-provider pacing: minimum seconds between requests, so auto-search
# over many scenes does not burst into 429s (Pixabay: 100 req/min).
_MIN_INTERVAL = {
    "pixabay": 0.65,
    "pexels": 0.35,
    "unsplash": 0.5,
    "flickr": 0.5,
    "archive": 0.5,
}
_last_request = {}
_cooldown_until = {}
_throttle_lock = threading.Lock()


def _parse_cache_key(key):
    """Disk key -> in-memory tuple, preserving types (int, None).

    Keys are stored as JSON lists. The legacy "|"-joined format turned
    per_keyword 6 into "6" (and orientation None into "None"), so the
    loaded key never matched a live lookup and the disk cache never hit
    after a restart; legacy keys are converted back here.
    """
    try:
        parsed = json.loads(key)
        if isinstance(parsed, list):
            return tuple(parsed)
    except (TypeError, ValueError):
        pass
    parts = key.split("|")
    if len(parts) == 5:
        if parts[3] == "None":
            parts[3] = None
        try:
            parts[4] = int(parts[4])
        except ValueError:
            pass
    return tuple(parts)


def configure_cache(path):
    """Persist search results on disk (7-day TTL) across restarts."""
    global _cache_path
    _cache_path = path
    try:
        with open(path) as f:
            stored = json.load(f)
        now = time.time()
        for key, entry in stored.items():
            if now - entry.get("at", 0) < _CACHE_TTL:
                parsed = _parse_cache_key(key)
                _cache[parsed] = entry["candidates"]
                _cache_at[parsed] = entry.get("at", now)
    except Exception:
        pass


def _save_cache():
    if not _cache_path:
        return
    # Scenes search in parallel; serialize writes and replace atomically
    # so a concurrent save cannot truncate the file mid-write. Original
    # timestamps are kept, otherwise every save would renew the TTL.
    with _cache_lock:
        try:
            os.makedirs(os.path.dirname(_cache_path), exist_ok=True)
            now = time.time()
            stored = {
                json.dumps(list(key)): {
                    "at": _cache_at.get(key, now), "candidates": value,
                }
                for key, value in _cache.items()
            }
            tmp_path = _cache_path + ".tmp"
            with open(tmp_path, "w") as f:
                json.dump(stored, f)
            os.replace(tmp_path, _cache_path)
        except Exception:
            pass


def _throttle(source):
    """Wait until this provider may be called again; False if cooling down."""
    with _throttle_lock:
        now = time.time()
        if _cooldown_until.get(source, 0) > now:
            return False
        wait = _last_request.get(source, 0) + _MIN_INTERVAL.get(source, 0.5) - now
        _last_request[source] = now + max(wait, 0)
    if wait > 0:
        time.sleep(wait)
    return True


def _vlog(message):
    print(f"[media] {message}", flush=True)


def _is_rate_limited(source, error):
    text = str(error)
    if "429" in text:
        return True
    # Unsplash signals its hourly quota (50 req/h on demo apps) with
    # 403, not 429; treating it as a generic error meant every scene
    # search kept hammering the API and collecting more 403s.
    return source == "unsplash" and "403" in text


def _note_rate_limited(source, error):
    match = re.search(r"retry-after=(\d+)", str(error))
    default = 600 if source == "unsplash" else 60
    cooldown = min(int(match.group(1)) if match else default, 900)
    _cooldown_until[source] = time.time() + cooldown
    _vlog(f"{source}: rate-limit, pauză {cooldown}s")
    return cooldown


def _candidate(source, media_type, media_id, thumb, preview_url, download_url,
               duration=0, width=0, height=0, title="", tags=None):
    return {
        "source": source,
        "type": media_type,
        "id": str(media_id),
        "thumb": thumb or "",
        "preview_url": preview_url or download_url or "",
        "download_url": download_url or "",
        "duration": duration or 0,
        "width": width or 0,
        "height": height or 0,
        "title": title or "",
        "tags": tags or [],
        "local_path": None,
    }


def normalize_pexels_videos(data):
    candidates = []
    for video in data.get("videos", []):
        files = video.get("video_files", [])
        # First HD file, whatever its resolution (user's explicit rule).
        hd = next(
            (f for f in files if f.get("quality") == "hd" and f.get("link")),
            None,
        )
        if hd is None:
            continue
        pictures = video.get("video_pictures") or []
        candidates.append(_candidate(
            "pexels", "video", video.get("id"),
            pictures[0].get("picture", "") if pictures else "",
            files[0].get("link", "") if files else "",
            hd["link"],
            duration=video.get("duration", 0),
            width=hd.get("width") or video.get("width", 0),
            height=hd.get("height") or video.get("height", 0),
            title=video.get("url", "").rstrip("/").split("/")[-1].replace("-", " "),
        ))
    return candidates


def normalize_pexels_photos(data):
    return [
        _candidate(
            "pexels", "photo", photo.get("id"),
            photo.get("src", {}).get("medium", ""),
            photo.get("src", {}).get("large", ""),
            photo.get("src", {}).get("original", ""),
            width=photo.get("width", 0), height=photo.get("height", 0),
            title=photo.get("alt", ""),
        )
        for photo in data.get("photos", [])
    ]


def normalize_pixabay_videos(data):
    candidates = []
    for video in data.get("hits", []):
        variants = video.get("videos", {})
        large = variants.get("large") or variants.get("medium") or {}
        tiny = variants.get("tiny") or {}
        if not large.get("url"):
            continue
        candidates.append(_candidate(
            "pixabay", "video", video.get("id"),
            tiny.get("thumbnail", ""), tiny.get("url", ""), large["url"],
            duration=video.get("duration", 0),
            width=large.get("width", 0), height=large.get("height", 0),
            tags=[t.strip() for t in (video.get("tags") or "").split(",")],
        ))
    return candidates


def normalize_pixabay_photos(data):
    return [
        _candidate(
            "pixabay", "photo", photo.get("id"),
            photo.get("previewURL", ""), photo.get("webformatURL", ""),
            photo.get("largeImageURL", ""),
            width=photo.get("imageWidth", 0),
            height=photo.get("imageHeight", 0),
            tags=[t.strip() for t in (photo.get("tags") or "").split(",")],
        )
        for photo in data.get("hits", [])
    ]


def normalize_unsplash_photos(data):
    if isinstance(data, dict) and data.get("errors"):
        raise ValueError("Unsplash: " + "; ".join(str(e) for e in data["errors"]))
    results = data.get("results", []) if isinstance(data, dict) else data
    return [
        _candidate(
            "unsplash", "photo", photo.get("id"),
            photo.get("urls", {}).get("thumb", ""),
            photo.get("urls", {}).get("regular", ""),
            photo.get("urls", {}).get("full", ""),
            width=photo.get("width", 0), height=photo.get("height", 0),
            title=photo.get("alt_description") or photo.get("description") or "",
            tags=[t.get("title", "") for t in photo.get("tags") or []],
        )
        for photo in results
    ]


def normalize_flickr_photos(data):
    if isinstance(data, dict) and data.get("stat") == "fail":
        raise ValueError(f"Flickr: {data.get('message', 'eroare API')}")
    candidates = []
    for photo in data.get("photos", {}).get("photo", []):
        base = (
            f"https://live.staticflickr.com/{photo['server']}/"
            f"{photo['id']}_{photo['secret']}"
        )
        candidates.append(_candidate(
            "flickr", "photo", photo.get("id"),
            photo.get("url_m") or f"{base}_m.jpg",
            photo.get("url_l") or f"{base}_b.jpg",
            photo.get("url_l") or photo.get("url_o") or f"{base}_b.jpg",
            width=photo.get("width_l") or 0,
            height=photo.get("height_l") or 0,
            title=photo.get("title", ""),
            tags=(photo.get("tags") or "").split(),
        ))
    return candidates


def _source_request(source, media_type, keyword, orientation, per_keyword, keys):
    """Return (url, headers, normalizer) or None if unsupported/no key."""
    term = quote_plus(keyword)
    if source == "pexels" and keys.get("pexels"):
        headers = {"Authorization": keys["pexels"]}
        if media_type == "video":
            url = (
                f"https://api.pexels.com/videos/search?query={term}"
                f"&per_page={per_keyword}"
            )
            if orientation:
                url += f"&orientation={orientation}"
            return url, headers, normalize_pexels_videos
        url = (
            f"https://api.pexels.com/v1/search?query={term}"
            f"&per_page={per_keyword}"
        )
        if orientation:
            url += f"&orientation={orientation}"
        return url, headers, normalize_pexels_photos
    if source == "pixabay" and keys.get("pixabay"):
        if media_type == "video":
            url = (
                f"https://pixabay.com/api/videos/?key={keys['pixabay']}"
                f"&q={term}&per_page={per_keyword}"
            )
            return url, None, normalize_pixabay_videos
        url = (
            f"https://pixabay.com/api/?key={keys['pixabay']}"
            f"&q={term}&per_page={per_keyword}"
        )
        return url, None, normalize_pixabay_photos
    if source == "unsplash" and media_type == "photo" and keys.get("unsplash"):
        # Current Unsplash auth: Authorization: Client-ID header
        # (client_id query param is legacy), plus Accept-Version.
        url = (
            f"https://api.unsplash.com/search/photos?page=1"
            f"&per_page={per_keyword}&query={term}"
        )
        if orientation in ("portrait", "landscape"):
            url += f"&orientation={orientation}"
        headers = {
            "Authorization": f"Client-ID {keys['unsplash']}",
            "Accept-Version": "v1",
        }
        return url, headers, normalize_unsplash_photos
    if source == "flickr" and media_type == "photo" and keys.get("flickr"):
        # text= full-text search (tags+tag_mode=all was far too strict for
        # multi-word keywords and returned nothing), relevance sort,
        # extras for direct URLs/tags. Licenses: CC BY / BY-SA / no known
        # restrictions / public domain.
        url = (
            "https://api.flickr.com/services/rest/?method=flickr.photos.search"
            f"&api_key={keys['flickr']}&text={term}&sort=relevance"
            "&media=photos&license=4,5,7,9,10"
            "&extras=url_m,url_l,tags,license"
            f"&per_page={per_keyword}&format=json&nojsoncallback=1"
        )
        return url, None, normalize_flickr_photos
    return None



def _archive_duration(value):
    """Archive.org file length: seconds, 'MM:SS' or 'HH:MM:SS'."""
    if not value:
        return 0
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    parts = str(value).split(":")
    try:
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60 + float(part)
        return seconds
    except ValueError:
        return 0


def _pick_archive_mp4(files):
    """Pick a playable MP4 derivative, preferring moderate size."""
    mp4s = [
        f for f in files or []
        if (f.get("name") or "").lower().endswith(".mp4")
        and "trailer" not in (f.get("name") or "").lower()
    ]
    if not mp4s:
        return None

    def size(f):
        try:
            return int(f.get("size") or 0)
        except (TypeError, ValueError):
            return 0

    # Prefer derivatives (streamable h.264) under ~300MB, smallest first
    # above a floor so we do not pick tiny previews.
    derivatives = [f for f in mp4s if f.get("source") == "derivative"] or mp4s
    usable = [f for f in derivatives if 0 < size(f) <= 300_000_000] or derivatives
    usable.sort(key=size)
    for f in usable:
        if size(f) >= 1_000_000:
            return f
    return usable[0]


def normalize_archive_doc(doc, metadata):
    """One advancedsearch doc + its metadata -> candidate or None."""
    identifier = doc.get("identifier")
    if not identifier or not metadata:
        return None
    chosen = _pick_archive_mp4(metadata.get("files"))
    if chosen is None:
        return None
    from urllib.parse import quote

    download_url = (
        f"https://archive.org/download/{quote(identifier)}/"
        f"{quote(chosen['name'])}"
    )
    title = doc.get("title") or identifier
    if doc.get("year"):
        title = f"{title} ({doc['year']})"
    return _candidate(
        "archive", "video", identifier,
        f"https://archive.org/services/img/{quote(identifier)}",
        download_url, download_url,
        duration=_archive_duration(chosen.get("length")),
        width=int(chosen.get("width") or 0),
        height=int(chosen.get("height") or 0),
        title=title,
        tags=[doc.get("licenseurl", "")] if doc.get("licenseurl") else [],
    )


def search_archive(keyword, per_keyword, fetch_json):
    """Archive.org movies: advancedsearch, then metadata per item."""
    from urllib.parse import quote_plus

    # licenseurl:* keeps only items with a stated license (CC/public
    # domain), downloads-desc surfaces the usable classics first.
    query = quote_plus(f"({keyword}) AND mediatype:movies AND licenseurl:*")
    url = (
        f"https://archive.org/advancedsearch.php?q={query}"
        "&fl[]=identifier,title,year,licenseurl,downloads"
        f"&rows={min(per_keyword, 4)}&sort[]=downloads+desc&output=json"
    )
    data = fetch_json(url, None)
    docs = (data or {}).get("response", {}).get("docs", [])
    candidates = []
    for doc in docs:
        identifier = doc.get("identifier")
        if not identifier:
            continue
        try:
            metadata = fetch_json(
                f"https://archive.org/metadata/{identifier}", None
            )
        except Exception as e:
            if _is_rate_limited(source, e):
                raise  # let the caller put the provider in cooldown
            continue
        candidate = normalize_archive_doc(doc, metadata)
        if candidate:
            candidates.append(candidate)
    return candidates

def search_media(keywords, sources, media_type, orientation, per_keyword,
                 fetch_json, keys, scene_duration=None, visual=None,
                 clip_enabled=True):
    """Search all keywords/sources; returns (ranked_candidates, errors).

    A failing or unconfigured source is reported in errors and does not
    kill the search. Results are cached per session.
    """
    candidates = []
    errors = {}
    # First two keyword sets are the literal ones; searching all of them
    # on every provider is what bursts rate limits and slows preselection.
    keywords = list(keywords or [])[:2]
    # "both": video sources give video, photo-only sources (Unsplash,
    # Flickr) give photos, Pexels/Pixabay give both. Without this the
    # photo sources silently never run while the UI type is "video".
    source_types = {
        "pexels": ["video", "photo"],
        "pixabay": ["video", "photo"],
        "unsplash": ["photo"],
        "flickr": ["photo"],
        "archive": ["video"],
    }
    key_env = {
        "pexels": "PEXELS_API_KEY",
        "pixabay": "PIXABAY_API_KEY",
        "unsplash": "UNSPLASH_ACCESS_KEY",
        "flickr": "FLICKR_API_KEY",
    }
    for source in sources or []:
        types = source_types.get(source, [media_type])
        if media_type in ("video", "photo"):
            types = [media_type] if media_type in types else []
            if not types:
                errors[source] = (
                    f"{source}: doar {'video' if source == 'archive' else 'foto'}"
                    f", tipul selectat e {media_type}"
                )
                continue
        # Photo-only sources have tight hourly quotas (Unsplash demo:
        # 50 req/h); one keyword set is enough for the photo reserve.
        source_keywords = keywords[:1] if source in ("unsplash", "flickr") else keywords
        for effective_type in types:
         for keyword in source_keywords:
            if source == "archive":
                cache_key = (source, effective_type, keyword, orientation, per_keyword)
                if cache_key in _cache:
                    _vlog(f"{source} '{keyword}': din cache "
                          f"({len(_cache[cache_key])} candidați)")
                    candidates.extend(_cache[cache_key])
                    continue
                if not _throttle(source):
                    errors[source] = "Archive.org: pauză după rate-limit"
                    continue
                _vlog(f"archive '{keyword}': caut...")
                try:
                    found = search_archive(keyword, per_keyword, fetch_json)
                    _vlog(f"archive '{keyword}': {len(found)} candidați")
                except Exception as e:
                    if _is_rate_limited(source, e):
                        wait = _note_rate_limited(source, e)
                        errors[source] = f"rate-limit, reîncearcă în {wait}s"
                    else:
                        errors[source] = str(e)
                    continue
                _cache[cache_key] = found
                _cache_at[cache_key] = time.time()
                _save_cache()
                candidates.extend(found)
                continue
            request = _source_request(
                source, effective_type, keyword, orientation, per_keyword, keys
            )
            if request is None:
                errors[source] = (
                    f"lipsește {key_env.get(source, 'cheia API')} din .env"
                )
                continue
            url, headers, normalizer = request
            cache_key = (source, effective_type, keyword, orientation, per_keyword)
            if cache_key in _cache:
                _vlog(f"{source}/{effective_type} '{keyword}': din cache "
                      f"({len(_cache[cache_key])} candidați)")
                candidates.extend(_cache[cache_key])
                continue
            if not _throttle(source):
                errors[source] = "pauză după rate-limit"
                continue
            _vlog(f"{source}/{effective_type} '{keyword}': caut...")
            try:
                found = normalizer(fetch_json(url, headers))
                _vlog(f"{source}/{effective_type} '{keyword}': "
                      f"{len(found)} candidați")
            except Exception as e:
                if _is_rate_limited(source, e):
                    wait = _note_rate_limited(source, e)
                    errors[source] = (
                        f"rate-limit, provider în pauză {wait}s; "
                        "rezultatele din cache rămân disponibile"
                    )
                else:
                    errors[source] = str(e)
                    _vlog(f"{source}: EROARE {e}")
                continue
            _cache[cache_key] = found
            _cache_at[cache_key] = time.time()
            _save_cache()
            candidates.extend(found)
    ranked = scenes.rank_candidates(
        candidates, keywords, orientation=orientation,
        scene_duration=scene_duration,
    )
    if clip_enabled and visual:
        # Optional local CLIP re-ranking; a no-op when the model is not
        # installed, so metadata order is the fallback everywhere.
        import clip_rank
        ranked = clip_rank.rerank(ranked, visual)
    return ranked, errors
