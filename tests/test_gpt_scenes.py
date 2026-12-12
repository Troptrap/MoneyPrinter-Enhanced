import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import gpt

SCRIPT = (
    "The engineer opened the laboratory door early in the morning. "
    "Inside, the prototype was already running its first test cycle."
)

VALID = """{"scenes": [
  {"narration": "The engineer opened the laboratory door early in the morning.",
   "visual": "engineer entering laboratory", "keywords": ["engineer laboratory"]},
  {"narration": "Inside, the prototype was already running its first test cycle.",
   "visual": "prototype testing", "keywords": ["prototype test"]}
]}"""


def test_split_ai_valid(monkeypatch):
    monkeypatch.setattr(gpt, "generate_response", lambda *a: VALID)
    scenes, source = gpt.split_script_into_scenes(SCRIPT, "g4f", "model")
    assert source == "ai" and len(scenes) == 2


def test_split_repair_then_ai(monkeypatch):
    answers = iter(["garbage, no json", VALID])
    monkeypatch.setattr(gpt, "generate_response", lambda *a: next(answers))
    scenes, source = gpt.split_script_into_scenes(SCRIPT, "g4f", "model")
    assert source == "ai" and len(scenes) == 2


def test_split_fallback_on_broken_ai(monkeypatch):
    monkeypatch.setattr(gpt, "generate_response", lambda *a: "still garbage")
    scenes, source = gpt.split_script_into_scenes(SCRIPT, "g4f", "model")
    assert source == "fallback" and scenes


def test_split_fallback_on_ai_exception(monkeypatch):
    def boom(*a):
        raise RuntimeError("provider down")

    monkeypatch.setattr(gpt, "generate_response", boom)
    scenes, source = gpt.split_script_into_scenes(SCRIPT, "g4f", "model")
    assert source == "fallback" and scenes


def test_generate_scene_keywords(monkeypatch):
    monkeypatch.setattr(
        gpt, "generate_response",
        lambda *a: '{"keyword_sets": [["a"], ["b"], ["c"]]}',
    )
    sets = gpt.generate_scene_keywords("n", "v", [["old"]], "g4f", "model")
    assert sets == [["a"], ["b"], ["c"]]


def test_generate_script_text_cleans(monkeypatch):
    monkeypatch.setattr(
        gpt, "generate_response", lambda *a: "**Hello** world. #tag"
    )
    assert gpt.generate_script_text("subject", 60, "g4f", "model") == "Hello world. tag"
