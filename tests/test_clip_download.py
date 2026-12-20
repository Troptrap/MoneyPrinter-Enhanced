import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import main


class FakeResponse:
    def __init__(self, chunks):
        self.chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield from self.chunks


@pytest.fixture()
def media_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "MEDIA_DIR", str(tmp_path))
    return tmp_path


def test_long_clip_downloads_in_full_not_head_trimmed(media_dir, monkeypatch):
    # Archive.org files are whole films/shows: the first seconds are the
    # intro, so a long clip must never be reduced to its head here.
    monkeypatch.setattr(
        main.requests, "get",
        lambda *a, **k: FakeResponse([b"full", b"film"]),
    )
    clip = {
        "source": "archive", "id": "apollo11", "type": "video",
        "duration": 3600,
        "download_url": "https://archive.org/download/apollo11/film.mp4",
    }
    path = main._download_selected_clip(clip)
    assert os.path.basename(path) == "archive_apollo11.mp4"
    with open(path, "rb") as f:
        assert f.read() == b"fullfilm"
    assert sorted(os.listdir(media_dir)) == ["archive_apollo11.mp4"]


def test_interrupted_download_is_not_cached(media_dir, monkeypatch):
    def dying_chunks():
        yield b"half"
        raise ConnectionError("connection dropped")

    monkeypatch.setattr(
        main.requests, "get",
        lambda *a, **k: FakeResponse(dying_chunks()),
    )
    clip = {"source": "pexels", "id": 1, "type": "video", "duration": 10,
            "download_url": "https://example.test/clip.mp4"}
    with pytest.raises(ConnectionError):
        main._download_selected_clip(clip)
    assert os.listdir(media_dir) == []


def test_empty_cached_file_is_redownloaded(media_dir, monkeypatch):
    (media_dir / "pexels_1.mp4").write_bytes(b"")
    monkeypatch.setattr(
        main.requests, "get", lambda *a, **k: FakeResponse([b"real"])
    )
    clip = {"source": "pexels", "id": 1, "type": "video", "duration": 10,
            "download_url": "https://example.test/clip.mp4"}
    path = main._download_selected_clip(clip)
    with open(path, "rb") as f:
        assert f.read() == b"real"


def test_empty_download_leaves_nothing_behind(media_dir, monkeypatch):
    monkeypatch.setattr(
        main.requests, "get", lambda *a, **k: FakeResponse([])
    )
    clip = {"source": "pexels", "id": 2, "type": "video", "duration": 12,
            "download_url": "https://example.test/clip.mp4"}
    with pytest.raises(RuntimeError):
        main._download_selected_clip(clip)
    assert os.listdir(media_dir) == []
