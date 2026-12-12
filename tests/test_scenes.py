import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Backend"))

import scenes

SCRIPT = (
    "The engineer opened the laboratory door early in the morning. "
    "Inside, the prototype was already running its first test cycle. "
    "By noon the results surprised the whole team completely."
)


def test_parse_valid_json():
    response = """{"scenes": [
        {"narration": "The engineer opened the laboratory door early in the morning.",
         "visual": "engineer entering a laboratory",
         "keywords": ["engineer laboratory", "lab door"]},
        {"narration": "Inside, the prototype was already running its first test cycle.",
         "visual": "prototype machine testing", "keywords": ["prototype testing"]},
        {"narration": "By noon the results surprised the whole team completely.",
         "visual": "surprised team looking at results", "keywords": ["team surprise"]}
    ]}"""
    result = scenes.parse_scenes_response(response, SCRIPT)
    assert result is not None and len(result) == 3
    assert result[0]["keywords"] == ["engineer laboratory", "lab door"]
    assert result[0]["est_duration"] > 0


def test_parse_fenced_json_with_prose():
    response = "Here are the scenes:\n```json\n" + (
        '{"scenes": [{"narration": "' + SCRIPT + '", "visual": "lab",'
        ' "keywords": ["laboratory"]}]}'
    ) + "\n```\nHope this helps!"
    result = scenes.parse_scenes_response(response, SCRIPT)
    # One AI scene holding 3 sentences is re-split on sentence boundaries.
    assert result is not None and len(result) >= 1
    assert " ".join(s["narration"] for s in result) == SCRIPT
    for scene in result:
        assert scene["narration"].rstrip().endswith(".")


def test_parse_rejects_rewritten_narration():
    response = (
        '{"scenes": [{"narration": "Something entirely different happened'
        ' somewhere else with other people entirely.", "visual": "x",'
        ' "keywords": ["x"]}]}'
    )
    assert scenes.parse_scenes_response(response, SCRIPT) is None


def test_parse_rejects_broken_json():
    assert scenes.parse_scenes_response("not json at all", SCRIPT) is None
    assert scenes.parse_scenes_response("", SCRIPT) is None
    assert scenes.parse_scenes_response('{"scenes": []}', SCRIPT) is None


def test_fallback_split_groups_sentences():
    result = scenes.fallback_split(SCRIPT, target_scene_seconds=7)
    assert result
    joined = " ".join(s["narration"] for s in result)
    assert scenes.coverage(SCRIPT, result) == 1.0
    assert joined.replace("  ", " ") == SCRIPT


def test_fallback_split_short_and_empty():
    assert scenes.fallback_split("") == []
    result = scenes.fallback_split("One short sentence.")
    assert len(result) == 1


def test_parse_keyword_sets():
    assert scenes.parse_keyword_sets(
        '{"keyword_sets": [["a b", "c"], ["d"], "e"]}'
    ) == [["a b", "c"], ["d"], ["e"]]
    assert scenes.parse_keyword_sets("garbage") == []


def test_rank_and_dedupe():
    candidates = [
        {"source": "pexels", "id": 1, "title": "city night traffic",
         "tags": ["city"], "width": 1920, "height": 1080, "duration": 10},
        {"source": "pexels", "id": 1, "title": "duplicate",
         "tags": [], "width": 100, "height": 100, "duration": 3},
        {"source": "pixabay", "id": 2, "title": "engineer in laboratory",
         "tags": ["engineer", "laboratory"], "width": 1080, "height": 1920,
         "duration": 8},
    ]
    ranked = scenes.rank_candidates(
        candidates, ["engineer laboratory"], orientation="portrait",
        scene_duration=7,
    )
    assert len(ranked) == 2
    assert ranked[0]["id"] == 2
    assert ranked[0]["score"] > ranked[1]["score"]


def test_clip_quotas_sum_to_scene_duration():
    selected = [{"duration": 10}, {"duration": 30}]
    quotas = scenes.clip_quotas(selected, 8)
    assert abs(sum(quotas) - 8) < 0.01
    assert quotas[1] > quotas[0]
    equal = scenes.clip_quotas([{"duration": 0}, {}], 9)
    assert equal == [4.5, 4.5]
    # Photo weighs 4s (frontend coverage), not an equal half.
    mixed = scenes.clip_quotas(
        [{"type": "photo", "duration": 0}, {"type": "video", "duration": 10}], 12
    )
    assert mixed[0] < 6 < mixed[1]
    assert abs(sum(mixed) - 12) < 0.01
    assert scenes.clip_quotas([], 9) == []


def test_enforce_sentence_boundaries_merges_fragment():
    scenes_in = [
        scenes.make_scene("The engineer opened the laboratory door and",
                          keywords=["lab"]),
        scenes.make_scene("walked inside slowly. The prototype was running.",
                          keywords=["prototype"]),
    ]
    result = scenes.enforce_sentence_boundaries(scenes_in)
    assert result[0]["narration"].endswith("walked inside slowly. The prototype was running.")
    assert "prototype" in result[0]["keywords"]


def test_enforce_sentence_boundaries_splits_long_scene():
    long_text = " ".join(
        f"Sentence number {i} has quite a few words in it here."
        for i in range(6)
    )
    result = scenes.enforce_sentence_boundaries(
        [scenes.make_scene(long_text, keywords=["x"])], target_scene_seconds=7
    )
    assert len(result) > 1
    for scene in result:
        assert scene["narration"].rstrip().endswith(".")


def test_split_sentences_keeps_abbreviations():
    assert scenes.split_sentences(
        "Dr. Popescu a ajuns la laborator. Apoi a pornit motorul."
    ) == ["Dr. Popescu a ajuns la laborator.", "Apoi a pornit motorul."]
    assert scenes.split_sentences(
        "Misiunea a costat aprox. 25 de miliarde. A durat ani."
    ) == ["Misiunea a costat aprox. 25 de miliarde.", "A durat ani."]
    assert scenes.split_sentences(
        "A ajuns pe str. Victoriei nr. 5 dimineața. A intrat."
    ) == ["A ajuns pe str. Victoriei nr. 5 dimineața.", "A intrat."]
    assert scenes.split_sentences(
        "A strigat: „Gata!” Toată lumea a aplaudat."
    ) == ["A strigat: „Gata!”", "Toată lumea a aplaudat."]


def test_enforce_sentence_boundaries_merges_abbreviation_fragment():
    scenes_in = [
        scenes.make_scene("Dr.", keywords=["x"]),
        scenes.make_scene("Popescu a vorbit despre misiune.", keywords=["y"]),
    ]
    result = scenes.enforce_sentence_boundaries(scenes_in)
    assert len(result) == 1
    assert result[0]["narration"].startswith("Dr. Popescu")
