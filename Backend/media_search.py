"""Unified stock-media search for the storyboard flow.

Normalizes Pexels/Pixabay/Unsplash/Flickr responses into one candidate
shape, deduplicates and ranks them (see scenes.rank_candidates).
The fetch function and API keys are injected, so tests can run with
simulated responses and no keys.
"""

from urllib.parse import quote_plus

import scenes

_cache = {}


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
    candidates = []
    for photo in data.get("photos", {}).get("photo", []):
        base = (
            f"https://live.staticflickr.com/{photo['server']}/"
            f"{photo['id']}_{photo['secret']}"
        )
        candidates.append(_candidate(
            "flickr", "photo", photo.get("id"),
            f"{base}_m.jpg", f"{base}_b.jpg", f"{base}_b.jpg",
            title=photo.get("title", ""),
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
        url = (
            f"https://api.unsplash.com/search/photos?page=1"
            f"&per_page={per_keyword}&query={term}"
            f"&client_id={keys['unsplash']}"
        )
        return url, None, normalize_unsplash_photos
    if source == "flickr" and media_type == "photo" and keys.get("flickr"):
        tags = quote_plus(keyword.replace(" ", ","))
        url = (
            "https://api.flickr.com/services/rest/?method=flickr.photos.search"
            f"&api_key={keys['flickr']}&tags={tags}&tag_mode=all"
            f"&license=4,5,6,7&per_page={per_keyword}"
            "&format=json&nojsoncallback=1"
        )
        return url, None, normalize_flickr_photos
    return None


def search_media(keywords, sources, media_type, orientation, per_keyword,
                 fetch_json, keys, scene_duration=None):
    """Search all keywords/sources; returns (ranked_candidates, errors).

    A failing or unconfigured source is reported in errors and does not
    kill the search. Results are cached per session.
    """
    candidates = []
    errors = {}
    for source in sources or []:
        for keyword in keywords or []:
            request = _source_request(
                source, media_type, keyword, orientation, per_keyword, keys
            )
            if request is None:
                errors[source] = "sursă neconfigurată sau tip nesuportat"
                continue
            url, headers, normalizer = request
            cache_key = (source, media_type, keyword, orientation, per_keyword)
            if cache_key in _cache:
                candidates.extend(_cache[cache_key])
                continue
            try:
                found = normalizer(fetch_json(url, headers))
            except Exception as e:
                errors[source] = str(e)
                continue
            _cache[cache_key] = found
            candidates.extend(found)
    ranked = scenes.rank_candidates(
        candidates, keywords, orientation=orientation,
        scene_duration=scene_duration,
    )
    return ranked, errors
