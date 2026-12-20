import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import media_search


def test_unsplash_header_auth_and_error():
    request = media_search._source_request(
        "unsplash", "photo", "apollo 11", "portrait", 8,
        {"unsplash": "KEY"},
    )
    url, headers, _ = request
    assert "client_id" not in url
    assert headers["Authorization"] == "Client-ID KEY"
    assert "orientation=portrait" in url
    try:
        media_search.normalize_unsplash_photos(
            {"errors": ["OAuth error: The access token is invalid"]}
        )
        raise AssertionError("should have raised")
    except ValueError as e:
        assert "OAuth error" in str(e)


def test_flickr_text_search_and_error():
    request = media_search._source_request(
        "flickr", "photo", "engineer laboratory", None, 8, {"flickr": "KEY"}
    )
    url, _, _ = request
    assert "text=engineer+laboratory" in url
    assert "tag_mode" not in url
    assert "extras=url_m,url_l,tags,license" in url
    try:
        media_search.normalize_flickr_photos(
            {"stat": "fail", "message": "Invalid API Key"}
        )
        raise AssertionError("should have raised")
    except ValueError as e:
        assert "Invalid API Key" in str(e)
    candidates = media_search.normalize_flickr_photos({"photos": {"photo": [{
        "id": "1", "server": "srv", "secret": "sec", "title": "Lab",
        "url_m": "https://example.test/m.jpg",
        "url_l": "https://example.test/l.jpg",
        "width_l": 1024, "height_l": 768, "tags": "lab engineer",
    }]}})
    assert candidates[0]["download_url"] == "https://example.test/l.jpg"
    assert candidates[0]["tags"] == ["lab", "engineer"]


ARCHIVE_DOC = {
    "identifier": "apollo11",
    "title": "Apollo 11",
    "year": 1969,
    "licenseurl": "https://creativecommons.org/publicdomain/mark/1.0/",
}
ARCHIVE_METADATA = {"files": [
    {"name": "apollo11_meta.xml", "format": "Metadata", "size": "1000"},
    {"name": "apollo11.mp4", "format": "MPEG4", "source": "derivative",
     "size": "50000000", "length": "12:34", "width": "640", "height": "480"},
    {"name": "apollo11_512kb.mp4", "format": "512Kb MPEG4",
     "source": "derivative", "size": "8000000", "length": "754"},
]}


def test_archive_normalize_picks_mp4():
    candidate = media_search.normalize_archive_doc(
        ARCHIVE_DOC, ARCHIVE_METADATA
    )
    assert candidate["source"] == "archive"
    assert candidate["download_url"].endswith("/apollo11/apollo11_512kb.mp4")
    assert candidate["duration"] == 754
    assert candidate["thumb"].endswith("/services/img/apollo11")
    assert "1969" in candidate["title"]


def test_archive_search_simulated():
    def fetch(url, headers=None):
        if "advancedsearch" in url:
            assert "mediatype%3Amovies" in url or "mediatype:movies" in url
            return {"response": {"docs": [ARCHIVE_DOC]}}
        return ARCHIVE_METADATA

    media_search._cache.clear()
    candidates, errors = media_search.search_media(
        ["apollo 11"], ["archive"], "video", "landscape", 8,
        fetch_json=fetch, keys={},
    )
    assert not errors
    assert len(candidates) == 1
    assert candidates[0]["source"] == "archive"


def test_both_type_runs_photo_sources():
    def fetch(url, headers=None):
        if "unsplash" in url:
            return {"results": [{
                "id": "u1", "width": 1080, "height": 1920,
                "alt_description": "apollo",
                "urls": {"small": "s", "regular": "r"},
                "tags": [{"title": "apollo"}],
            }]}
        return {"photos": {"photo": [{
            "id": "f1", "server": "s", "secret": "x", "title": "apollo",
            "url_m": "m", "url_l": "l", "tags": "apollo",
        }]}}

    media_search._cache.clear()
    candidates, errors = media_search.search_media(
        ["apollo"], ["unsplash", "flickr"], "both", "portrait", 8,
        fetch_json=fetch, keys={"unsplash": "K", "flickr": "K"},
    )
    assert not errors
    assert {c["source"] for c in candidates} == {"unsplash", "flickr"}
    _, errors = media_search.search_media(
        ["apollo"], ["flickr"], "both", "portrait", 8,
        fetch_json=fetch, keys={},
    )
    assert "FLICKR_API_KEY" in errors["flickr"]


def test_rate_limit_cooldown_skips_provider():
    calls = []

    def fetch(url, headers=None):
        calls.append(url)
        raise RuntimeError("HTTP 429 retry-after=30: Too many requests")

    media_search._cache.clear()
    media_search._cooldown_until.clear()
    media_search._last_request.clear()
    _, errors = media_search.search_media(
        ["apollo", "moon"], ["pixabay"], "both", "portrait", 6,
        fetch_json=fetch, keys={"pixabay": "K"},
    )
    assert len(calls) == 1  # rest skipped during cooldown
    assert "rate-limit" in errors["pixabay"]
    media_search._cooldown_until.clear()


def test_disk_cache_hits_after_restart(tmp_path=None):
    import tempfile

    path = os.path.join(
        str(tmp_path) if tmp_path else tempfile.mkdtemp(), "cache.json"
    )
    calls = []

    def fetch(url, headers=None):
        calls.append(url)
        return {"hits": [{
            "id": 1, "duration": 10, "tags": "cat",
            "videos": {
                "large": {"url": "https://x/v.mp4", "width": 1080,
                          "height": 1920},
                "tiny": {"url": "https://x/t.mp4", "thumbnail": ""},
            },
        }]}

    args = dict(
        keywords=["cat"], sources=["pixabay"], media_type="video",
        orientation="portrait", per_keyword=6, fetch_json=fetch,
        keys={"pixabay": "K"},
    )
    media_search._cache.clear()
    media_search._cache_at.clear()
    media_search.configure_cache(path)
    media_search.search_media(**args)
    assert len(calls) == 1
    # Simulate a restart: only the disk cache survives.
    media_search._cache.clear()
    media_search._cache_at.clear()
    media_search.configure_cache(path)
    candidates, _ = media_search.search_media(**args)
    assert len(candidates) == 1
    assert len(calls) == 1  # served from disk, provider not hit again


def test_unsplash_403_is_rate_limit_with_cooldown():
    calls = []

    def fetch(url, headers=None):
        calls.append(url)
        raise RuntimeError("HTTP 403: Rate Limit Exceeded")

    media_search._cache.clear()
    media_search._cooldown_until.clear()
    media_search._last_request.clear()
    _, errors = media_search.search_media(
        ["apollo", "moon"], ["unsplash"], "both", "portrait", 6,
        fetch_json=fetch, keys={"unsplash": "K"},
    )
    # One keyword set only for photo sources, then cooldown stops rest.
    assert len(calls) == 1
    assert "rate-limit" in errors["unsplash"]
    assert media_search._cooldown_until["unsplash"] > 0
    media_search._cooldown_until.clear()
