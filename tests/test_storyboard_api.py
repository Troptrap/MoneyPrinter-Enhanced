import os
import subprocess
import sys
import wave

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import main
import scenes as scenes_mod

SCRIPT = (
    "The engineer opened the laboratory door early in the morning. "
    "Inside, the prototype was already running its first test cycle."
)

PEXELS_FIXTURE = {
    "videos": [
        {
            "id": 1448735,
            "duration": 12,
            "width": 2048,
            "height": 1080,
            "url": "https://www.pexels.com/video/engineer-in-laboratory-1448735/",
            "video_files": [
                {"quality": "sd", "link": "https://example.test/sd.mp4",
                 "width": 640, "height": 338},
                {"quality": "hd", "link": "https://example.test/hd.mp4",
                 "width": 2048, "height": 1080},
                {"quality": "hd", "link": "https://example.test/hd4k.mp4",
                 "width": 4096, "height": 2160},
            ],
            "video_pictures": [{"picture": "https://example.test/thumb.jpg"}],
        },
        {
            "id": 999,
            "duration": 5,
            "video_files": [
                {"quality": "sd", "link": "https://example.test/only-sd.mp4"}
            ],
            "video_pictures": [],
        },
    ]
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "PROJECT_PATH", str(tmp_path / "project.json"))
    main.app.config["TESTING"] = True
    return main.app.test_client()


def _make_clip(path, seconds=3):
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i",
         f"testsrc=size=720x1280:rate=30:duration={seconds}",
         "-c:v", "libx264", "-preset", "ultrafast", str(path)],
        check=True, capture_output=True,
    )
    return str(path)


def _make_image(path):
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=blue:size=720x1280",
         "-frames:v", "1", str(path)],
        check=True, capture_output=True,
    )
    return str(path)


def _fake_tts_sync(text, output, voice="Zephyr"):
    with wave.open(output, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00" * 24000 * 2)  # 2 seconds of silence
    return output


def test_project_roundtrip_and_404(client):
    assert client.get("/api/project").status_code == 404
    project = scenes_mod.default_project()
    project["script"] = SCRIPT
    assert client.post("/api/project", json=project).status_code == 200
    loaded = client.get("/api/project").get_json()
    assert loaded["script"] == SCRIPT


def test_split_and_search_simulated(client, monkeypatch):
    monkeypatch.setattr(
        main.gpt, "generate_response",
        lambda *a: (
            '{"scenes": ['
            '{"narration": "The engineer opened the laboratory door early in the morning.",'
            ' "visual": "engineer laboratory", "keywords": ["engineer laboratory"]},'
            '{"narration": "Inside, the prototype was already running its first test cycle.",'
            ' "visual": "prototype testing", "keywords": ["prototype testing"]}]}'
        ),
    )
    response = client.post(
        "/api/scenes/split",
        json={"script": SCRIPT, "aiModel": "g4f", "g4fmodel": "m"},
    )
    data = response.get_json()
    assert data["source"] == "ai" and len(data["scenes"]) == 2

    monkeypatch.setattr(main, "PEXELS_API_KEY", "test-key")
    monkeypatch.setattr(
        main, "_fetch_media_json", lambda url, headers=None: PEXELS_FIXTURE
    )
    import media_search
    media_search._cache.clear()
    response = client.post(
        "/api/media/search",
        json={"keywords": ["engineer laboratory"], "sources": ["pexels"],
              "type": "video", "orientation": "portrait"},
    )
    data = response.get_json()
    # Only the video with an HD file survives; first HD link wins.
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["download_url"] == "https://example.test/hd.mp4"


def test_voiceover_and_render_end_to_end(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main.gemini_live, "tts_sync", _fake_tts_sync)
    clip = _make_clip(tmp_path / "clip.mp4")
    image = _make_image(tmp_path / "img.png")

    project = scenes_mod.default_project()
    project["script"] = SCRIPT
    scene1 = scenes_mod.make_scene(
        "The engineer opened the laboratory door early in the morning.",
        visual="engineer laboratory", keywords=["engineer laboratory"],
        scene_id="s1",
    )
    scene1["selected"] = [{
        "source": "pexels", "type": "video", "id": "1", "duration": 3,
        "download_url": "https://example.test/hd.mp4", "local_path": clip,
    }]
    scene2 = scenes_mod.make_scene(
        "Inside, the prototype was already running its first test cycle.",
        visual="prototype testing", keywords=["prototype testing"],
        scene_id="s2",
    )
    scene2["selected"] = [{
        "source": "unsplash", "type": "photo", "id": "2", "duration": 0,
        "download_url": "https://example.test/img.png", "local_path": image,
    }]
    project["scenes"] = [scene1, scene2]
    assert client.post("/api/project", json=project).status_code == 200

    # Render before voiceover must complain about the scenes.
    response = client.post("/api/project/render", json={"format": "portrait"})
    assert response.status_code == 400
    assert set(response.get_json()["scenes"]) == {"s1", "s2"}

    response = client.post(
        "/api/project/voiceover",
        json={"voice": "Zephyr", "ttsengine": "gemini"},
    )
    assert response.status_code == 200, response.get_json()
    project = response.get_json()["project"]
    assert project["scenes"][0]["audio"]["duration"] == pytest.approx(2.0, abs=0.2)
    assert project["scenes"][0]["audio"]["pause_after"] == 1.5
    assert project["scenes"][1]["audio"]["start"] == pytest.approx(3.5, abs=0.2)
    assert os.path.exists(project["subtitles_path"])
    with open(project["subtitles_path"]) as f:
        assert "-->" in f.read()

    response = client.post("/api/project/render", json={"format": "portrait"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["output_url"] == "output.mp4"
    output = os.path.join(main.FRONTEND_DIR, "output.mp4")
    assert os.path.exists(output)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", output],
        capture_output=True, text=True, check=True,
    )
    assert float(probe.stdout.strip()) == pytest.approx(5.5, abs=0.6)
