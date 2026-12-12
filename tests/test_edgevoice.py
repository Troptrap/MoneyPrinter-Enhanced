import asyncio
import json
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

# edge_tts is not needed for these tests; stub it before importing edgevoice.
sys.modules.setdefault("edge_tts", types.ModuleType("edge_tts"))

import edgevoice


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


def _setup(tmp_path, monkeypatch, fetch):
    path = tmp_path / "microsoft_voices.json"
    monkeypatch.setattr(edgevoice, "VOICES_PATH", str(path))
    monkeypatch.setattr(edgevoice.edge_tts, "list_voices", fetch, raising=False)
    return path


def test_fresh_cache_skips_network(tmp_path, monkeypatch):
    calls = []

    async def fetch():
        calls.append(1)
        return []

    path = _setup(tmp_path, monkeypatch, fetch)
    path.write_text('{"ro-RO": []}', encoding="utf-8")
    _run(edgevoice.voices_list())
    assert calls == []
    assert json.loads(path.read_text(encoding="utf-8")) == {"ro-RO": []}


def test_stale_cache_refreshes(tmp_path, monkeypatch):
    async def fetch():
        return [{"Locale": "ro-RO", "ShortName": "ro-RO-EmilNeural"}]

    path = _setup(tmp_path, monkeypatch, fetch)
    path.write_text("{}", encoding="utf-8")
    old = time.time() - edgevoice.VOICES_MAX_AGE_SECONDS - 60
    os.utime(path, (old, old))
    _run(edgevoice.voices_list())
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "ro-RO": [{"ro-RO-EmilNeural": "Emil"}]
    }


def test_network_failure_keeps_existing_list(tmp_path, monkeypatch):
    async def fetch():
        raise ConnectionError("no network")

    path = _setup(tmp_path, monkeypatch, fetch)
    path.write_text('{"ro-RO": []}', encoding="utf-8")
    old = time.time() - edgevoice.VOICES_MAX_AGE_SECONDS - 60
    os.utime(path, (old, old))
    _run(edgevoice.voices_list())  # must not raise
    assert json.loads(path.read_text(encoding="utf-8")) == {"ro-RO": []}


def test_network_failure_without_cache_writes_empty(tmp_path, monkeypatch):
    async def fetch():
        raise ConnectionError("no network")

    path = _setup(tmp_path, monkeypatch, fetch)
    _run(edgevoice.voices_list())  # must not raise
    assert json.loads(path.read_text(encoding="utf-8")) == {}
