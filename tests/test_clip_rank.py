import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import clip_rank

JPEG = b"\xff\xd8\xff" + b"x" * 100


class FakeEncoder:
    model_name = "fake.gguf"

    def __init__(self, vectors_by_url_part):
        self.vectors = vectors_by_url_part
        self.image_calls = 0

    def encode_text(self, text):
        return [1.0, 0.0]

    def encode_image(self, path):
        self.image_calls += 1
        with open(path, "rb") as f:
            marker = f.read().decode("utf-8", "ignore")
        for part, vec in self.vectors.items():
            if part in marker:
                return vec
        return [0.0, 1.0]


def candidate(cid, score, thumb=None):
    return {"source": "pexels", "type": "video", "id": cid,
            "thumb": thumb or f"https://example.test/{cid}.jpg",
            "score": score, "title": cid}


def fetch_factory():
    def fetch(url):
        return JPEG + url.encode()
    return fetch


def test_rerank_orders_by_clip_with_metadata_tiebreak(tmp_path):
    encoder = FakeEncoder({
        "a.jpg": [0.20, 0.98],   # metadata top, visually weak
        "b.jpg": [0.30, 0.95],   # visually best
        "c.jpg": [0.30, 0.95],   # same CLIP as b, better metadata
    })
    candidates = [candidate("a", 5.0), candidate("c", 4.0),
                  candidate("b", 1.0)]
    ranked = clip_rank.rerank(
        candidates, "a red tractor", encoder=encoder,
        fetch_bytes=fetch_factory(), thumb_dir=str(tmp_path / "thumbs"),
        cache_path=str(tmp_path / "emb.json"))
    assert [c["id"] for c in ranked] == ["c", "b", "a"]
    assert ranked[0]["clip_score"] == 0.30
    # originals (media cache objects) are not mutated
    assert all("clip_score" not in c for c in candidates)


def test_unscored_candidates_keep_metadata_order_after_scored(tmp_path):
    encoder = FakeEncoder({"a.jpg": [0.10, 0.99]})

    def fetch(url):
        if "bad" in url:
            raise OSError("boom")
        return JPEG + url.encode()

    candidates = [candidate("bad", 9.0), candidate("a", 1.0),
                  candidate("nothumb", 8.0, thumb="")]
    candidates[2]["thumb"] = ""
    ranked = clip_rank.rerank(
        candidates, "visual", encoder=encoder, fetch_bytes=fetch,
        thumb_dir=str(tmp_path / "thumbs"),
        cache_path=str(tmp_path / "emb.json"))
    assert [c["id"] for c in ranked] == ["a", "bad", "nothumb"]


def test_embedding_cache_avoids_reencode(tmp_path):
    encoder = FakeEncoder({"a.jpg": [0.25, 0.97]})
    kwargs = dict(encoder=encoder, fetch_bytes=fetch_factory(),
                  thumb_dir=str(tmp_path / "thumbs"),
                  cache_path=str(tmp_path / "emb.json"))
    clip_rank.rerank([candidate("a", 1.0)], "visual", **kwargs)
    assert encoder.image_calls == 1
    ranked = clip_rank.rerank([candidate("a", 1.0)], "visual", **kwargs)
    assert encoder.image_calls == 1
    assert ranked[0]["clip_score"] == 0.25


def test_top_n_limits_scoring(tmp_path):
    encoder = FakeEncoder({})
    candidates = [candidate(str(i), 100 - i) for i in range(20)]
    ranked = clip_rank.rerank(
        candidates, "visual", encoder=encoder,
        fetch_bytes=fetch_factory(), thumb_dir=str(tmp_path / "thumbs"),
        cache_path=str(tmp_path / "emb.json"), top_n=16)
    assert encoder.image_calls == 16
    assert len(ranked) == 20
    assert all("clip_score" not in c for c in ranked[16:])


def test_no_visual_or_no_encoder_is_noop():
    candidates = [candidate("a", 1.0)]
    assert clip_rank.rerank(candidates, "", encoder=FakeEncoder({})) is candidates
    assert clip_rank.rerank([], "visual", encoder=FakeEncoder({})) == []


def test_find_installation_env_override_and_missing(tmp_path):
    lib_dir = tmp_path / "build"
    lib_dir.mkdir()
    clip_lib, _ = clip_rank._lib_names()
    (lib_dir / clip_lib).write_bytes(b"x")
    model = tmp_path / "model.gguf"
    model.write_bytes(b"x")
    env = {"CLIP_LIB_DIR": str(lib_dir), "CLIP_MODEL_PATH": str(model)}
    found_lib, found_model = clip_rank.find_installation(
        env, root=str(tmp_path / "root"), home=str(tmp_path / "home"))
    assert found_lib == str(lib_dir)
    assert found_model == str(model)
    assert clip_rank.find_installation(
        {}, root=str(tmp_path / "root"),
        home=str(tmp_path / "home")) == (None, None)


def test_threads_and_enabled_parsing():
    assert clip_rank._threads({"CLIP_THREADS": "8"}) == 8
    assert clip_rank._threads({"CLIP_THREADS": "junk"}) == min(
        4, os.cpu_count() or 1)
    assert clip_rank._threads({"CLIP_THREADS": "99"}) == 16
    assert clip_rank._enabled({}) is True
    assert clip_rank._enabled({"CLIP_ENABLED": "0"}) is False
    assert clip_rank._enabled({"CLIP_ENABLED": "auto"}) is True


def test_sanitize_visual_folds_diacritics_and_spaces():
    assert clip_rank._sanitize_visual(
        "  un  tractor   roșu — în câmp… ") == "un tractor rosu in camp..."
    assert clip_rank._sanitize_visual("") == ""
    assert clip_rank._sanitize_visual(None) == ""


def test_small_thumb_url():
    pexels = {"thumb": "https://images.pexels.com/photos/1/x.jpeg"}
    assert clip_rank._small_thumb_url(pexels).endswith(
        "?auto=compress&w=320")
    pixabay = {"thumb": "https://cdn.pixabay.com/photo/x_640.jpg"}
    assert clip_rank._small_thumb_url(pixabay).endswith("_340.jpg")
    other = {"thumb": "https://example.test/x.jpg"}
    assert clip_rank._small_thumb_url(other) == other["thumb"]


def test_cached_embedding_skips_thumb_download(tmp_path):
    encoder = FakeEncoder({"a.jpg": [0.25, 0.97]})
    kwargs = dict(encoder=encoder, thumb_dir=str(tmp_path / "thumbs"),
                  cache_path=str(tmp_path / "emb.json"))
    clip_rank.rerank([candidate("a", 1.0)], "visual",
                     fetch_bytes=fetch_factory(), **kwargs)
    # Thumb cache wiped and network down: embedding cache alone suffices.
    import shutil
    shutil.rmtree(tmp_path / "thumbs")

    def broken_fetch(url):
        raise OSError("network down")

    ranked = clip_rank.rerank([candidate("a", 1.0)], "visual",
                              fetch_bytes=broken_fetch, **kwargs)
    assert ranked[0]["clip_score"] == 0.25


def test_parallel_same_thumb_download(tmp_path):
    import threading
    import time

    def slow_fetch(url):
        time.sleep(0.05)
        return JPEG + url.encode()

    results, errors = [], []

    def worker():
        try:
            results.append(clip_rank._thumb_path(
                "https://example.test/a.jpg", slow_fetch, str(tmp_path)))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert len(set(results)) == 1
    assert os.path.getsize(results[0]) > 0
