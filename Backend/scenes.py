"""Scene model, AI-response parsing/validation, deterministic fallback,
candidate ranking and clip quotas for the storyboard flow.

A scene is one visual idea (~4-10s of narration). It replaces the
paragraph as the unit of generation, timing and media search.
"""

import json
import re
import uuid

WORDS_PER_SECOND = 2.5
DEFAULT_TARGET_SCENE_SECONDS = 7
MIN_COVERAGE = 0.9

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "for",
    "with", "is", "are", "was", "were", "be", "been", "it", "its", "this",
    "that", "these", "those", "as", "at", "by", "from", "not", "no", "yes",
    "you", "your", "we", "our", "they", "their", "he", "she", "his", "her",
    "un", "o", "și", "si", "de", "la", "în", "in", "pe", "cu", "este",
    "sunt", "care", "mai", "din", "pentru", "nu", "se", "a", "al", "ai",
    "ale", "cel", "cea", "cei", "cele", "unui", "unei", "prin", "după",
}


def estimate_duration(text):
    """Rough spoken duration in seconds, before real TTS timings exist."""
    words = len(normalize_words(text))
    return round(words / WORDS_PER_SECOND, 2) if words else 0.0


def normalize_words(text):
    return re.findall(r"[a-z0-9ăâîșşțţ]+", (text or "").lower())


def make_scene(narration, visual="", keywords=None, scene_id=None):
    narration = (narration or "").strip()
    return {
        "id": scene_id or f"s{uuid.uuid4().hex[:8]}",
        "narration": narration,
        "visual": (visual or "").strip(),
        "keywords": [k.strip() for k in (keywords or []) if k and k.strip()],
        "keyword_alternatives": [],
        "est_duration": estimate_duration(narration),
        "audio": None,
        "words": [],
        "selected": [],
    }


def coverage(script, scenes):
    """Fraction of the script's words present, in order, in the scenes.

    Guards against an AI that rewrites, omits or invents narration while
    splitting. Uses longest-common-subsequence style matching on words,
    which is fine for script-sized inputs.
    """
    script_words = normalize_words(script)
    if not script_words:
        return 0.0
    scene_words = []
    for scene in scenes:
        scene_words.extend(normalize_words(scene.get("narration", "")))
    if not scene_words:
        return 0.0
    # Greedy in-order match: count script words found in scene order.
    matched = 0
    pos = 0
    for word in script_words:
        try:
            idx = scene_words.index(word, pos)
        except ValueError:
            continue
        matched += 1
        pos = idx + 1
    return matched / len(script_words)


def _extract_json(text):
    """Extract the first JSON object/array from an AI response."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def parse_scenes_response(response, script):
    """Parse an AI scene-split response. Returns scenes or None.

    Accepts {"scenes": [...]} or a bare list. Rejects responses whose
    narration does not cover the script (rewritten/omitted text).
    """
    data = _extract_json(response)
    if data is None:
        return None
    raw_scenes = data.get("scenes") if isinstance(data, dict) else data
    if not isinstance(raw_scenes, list) or not raw_scenes:
        return None
    scenes = []
    for raw in raw_scenes:
        if not isinstance(raw, dict):
            return None
        narration = (raw.get("narration") or raw.get("text") or "").strip()
        if not narration:
            return None
        keywords = raw.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        scenes.append(
            make_scene(
                narration,
                visual=raw.get("visual") or "",
                keywords=[str(k) for k in keywords],
            )
        )
    if coverage(script, scenes) < MIN_COVERAGE:
        return None
    return enforce_sentence_boundaries(scenes)


def _fallback_keywords(text, limit=3):
    counts = {}
    for word in normalize_words(text):
        if word not in STOPWORDS and len(word) > 2:
            counts[word] = counts.get(word, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [word for word, _ in ranked[:limit]]


def fallback_split(script, target_scene_seconds=DEFAULT_TARGET_SCENE_SECONDS,
                   sentence_splitter=None):
    """Deterministic scene split without AI.

    Groups consecutive sentences up to the target spoken duration.
    """
    script = (script or "").strip()
    if not script:
        return []
    if sentence_splitter is None:
        sentences = split_sentences(script)
    else:
        sentences = sentence_splitter(script)
    sentences = [s.strip() for s in sentences if s and s.strip()]
    if not sentences:
        return [make_scene(script, keywords=_fallback_keywords(script))]

    target_words = max(5, int(target_scene_seconds * WORDS_PER_SECOND))
    scenes = []
    current = []
    current_words = 0
    for sentence in sentences:
        words = len(normalize_words(sentence))
        if current and current_words + words > target_words * 1.3:
            text = " ".join(current)
            scenes.append(make_scene(text, keywords=_fallback_keywords(text)))
            current, current_words = [], 0
        current.append(sentence)
        current_words += words
    if current:
        text = " ".join(current)
        scenes.append(make_scene(text, keywords=_fallback_keywords(text)))
    return scenes


def parse_keyword_sets(response):
    """Parse AI keyword regeneration: list of keyword lists, or []."""
    data = _extract_json(response)
    if data is None:
        return []
    raw_sets = data.get("keyword_sets") if isinstance(data, dict) else data
    if not isinstance(raw_sets, list):
        return []
    sets = []
    for raw in raw_sets:
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, list):
            cleaned = [str(k).strip() for k in raw if str(k).strip()]
            if cleaned:
                sets.append(cleaned)
    return sets


def dedupe_candidates(candidates):
    seen = set()
    unique = []
    for cand in candidates:
        key = (cand.get("source"), str(cand.get("id")))
        if key in seen:
            continue
        seen.add(key)
        unique.append(cand)
    return unique


def rank_candidates(candidates, keywords, orientation=None, scene_duration=None):
    """Free metadata ranking: tag/title match, orientation, duration, HD."""
    keyword_words = set()
    for keyword in keywords or []:
        keyword_words.update(normalize_words(keyword))

    def score(cand):
        value = 0.0
        haystack = set(normalize_words(cand.get("title") or ""))
        for tag in cand.get("tags") or []:
            haystack.update(normalize_words(str(tag)))
        if keyword_words:
            value += 3.0 * len(keyword_words & haystack) / len(keyword_words)
        width, height = cand.get("width") or 0, cand.get("height") or 0
        if orientation == "portrait" and height > width:
            value += 1.0
        elif orientation == "landscape" and width > height:
            value += 1.0
        duration = cand.get("duration") or 0
        if scene_duration and duration:
            value += 1.0 if duration >= scene_duration else duration / scene_duration
        if height >= 720 or width >= 1280:
            value += 0.5
        return round(value, 3)

    ranked = dedupe_candidates(candidates)
    for cand in ranked:
        cand["score"] = score(cand)
    ranked.sort(key=lambda c: -c["score"])
    return ranked


def clip_quotas(selected, scene_duration):
    """Split a scene's duration among its selected clips.

    Proportional to clip durations when known, equal otherwise. The
    quotas always sum to scene_duration (last clip absorbs rounding).
    """
    if not selected or not scene_duration or scene_duration <= 0:
        return []
    # A photo has no duration; weight it as PHOTO_COVERAGE_SECONDS in
    # storyboard.js (4s) so a mixed photo+video scene does not split
    # equally and stretch the still over half the scene.
    durations = [
        float(c.get("duration") or 0) or (4.0 if c.get("type") == "photo" else 0)
        for c in selected
    ]
    if all(d > 0 for d in durations):
        total = sum(durations)
        quotas = [scene_duration * d / total for d in durations]
    else:
        quotas = [scene_duration / len(selected)] * len(selected)
    quotas[-1] = scene_duration - sum(quotas[:-1])
    return [round(q, 3) for q in quotas]


def selected_duration(selected):
    return round(sum(float(c.get("duration") or 0) for c in selected or []), 2)


def default_project():
    return {
        "version": 1,
        "subject": "",
        "script": "",
        "settings": {
            "format": "portrait",
            "subtitles_position": "2",
            "voice": "Zephyr",
            "ttsengine": "gemini",
            "aiModel": "gemmini",
            "g4fmodel": "",
            "use_music": False,
            "bg_song": None,
            "target_scene_seconds": DEFAULT_TARGET_SCENE_SECONDS,
            "target_script_seconds": 60,
            "subtitles": {
                "format": "srt",
                "font": "bold_font",
                "font_size": 18,
                "primary_color": "&H00FFFF",
                "outline_color": "&H000000",
                "highlight_color": "&H0000FF",
            },
        },
        "scenes": [],
        "audio_path": None,
        "subtitles_path": None,
        "output_path": None,
    }


_SENTENCE_END = re.compile(r"[.!?…][\"'”’)]?\s*$")

# Abbreviations whose period does not end a sentence (RO + EN).
_ABBREVIATIONS = {
    "dr", "dra", "dl", "dna", "d-na", "prof", "ing", "nr", "str", "bd",
    "b-dul", "aprox", "cca", "pag", "cap", "vol", "ed", "fig", "min",
    "max", "st", "mr", "mrs", "ms", "vs",
}
_WORD_PERIOD = re.compile(r"\b([A-Za-zĂÂÎȘȚăâîșț][A-Za-zĂÂÎȘȚăâîșț-]*)\.")


def _protect_abbreviations(text):
    """Hide abbreviation periods from the sentence splitter."""
    def hide(match):
        return match.group(0).replace(".", "\u0001")

    text = re.sub(r"\b(?:[A-ZĂÂÎȘȚ]\.){2,}", hide, text)            # U.S.A.
    text = re.sub(r"\b(?:e\.g|i\.e)\.", hide, text)                 # e.g. / i.e.
    text = re.sub(r"\b[A-ZĂÂÎȘȚ]\.(?=\s+[A-ZĂÂÎȘȚ])", hide, text)   # A. Popescu
    return _WORD_PERIOD.sub(
        lambda m: hide(m) if m.group(1).lower() in _ABBREVIATIONS else m.group(0),
        text,
    )


def split_sentences(text):
    """Split text into sentences on final punctuation (. ! ? …)."""
    protected = _protect_abbreviations((text or "").strip())
    parts = re.split(
        r"(?:(?<=[.!?…])|(?<=[.!?…][\"”’']))\s+(?=[A-ZĂÂÎȘȚ0-9\"“])",
        protected,
    )
    return [p.replace("\u0001", ".").strip() for p in parts if p and p.strip()]


def _ends_sentence(narration):
    """True when the narration ends a sentence, abbreviations aside."""
    text = (narration or "").rstrip()
    match = re.search(
        r"\b([A-Za-zĂÂÎȘȚăâîșț][A-Za-zĂÂÎȘȚăâîșț-]*)\.[\"'”’)]?$", text
    )
    if match and match.group(1).lower() in _ABBREVIATIONS:
        return False
    if re.search(r"\b(?:[A-ZĂÂÎȘȚ]\.){2,}[\"'”’)]?$", text):
        return False
    return bool(_SENTENCE_END.search(text))


def enforce_sentence_boundaries(scenes, target_scene_seconds=DEFAULT_TARGET_SCENE_SECONDS):
    """Make every scene start and end on a sentence boundary.

    AI splits sometimes cut mid-sentence. Fragments that do not end a
    sentence are merged with the following scene; scenes holding several
    sentences well past the target duration are split back into
    sentence groups, inheriting visual/keywords.
    """
    if not scenes:
        return scenes
    merged = []
    for scene in scenes:
        if merged and not _ends_sentence(merged[-1]["narration"]):
            merged[-1]["narration"] = (
                merged[-1]["narration"].rstrip() + " " + scene["narration"].lstrip()
            )
            for keyword in scene.get("keywords") or []:
                if keyword not in merged[-1]["keywords"]:
                    merged[-1]["keywords"].append(keyword)
        else:
            merged.append(dict(scene))

    target_words = max(5, int(target_scene_seconds * WORDS_PER_SECOND))
    result = []
    for scene in merged:
        sentences = split_sentences(scene["narration"])
        total_words = len(normalize_words(scene["narration"]))
        if len(sentences) <= 1 or total_words <= target_words * 1.5:
            scene["est_duration"] = estimate_duration(scene["narration"])
            result.append(scene)
            continue
        current, current_words = [], 0
        for sentence in sentences:
            words = len(normalize_words(sentence))
            if current and current_words + words > target_words * 1.3:
                result.append(make_scene(
                    " ".join(current), visual=scene.get("visual", ""),
                    keywords=list(scene.get("keywords") or []),
                ))
                current, current_words = [], 0
            current.append(sentence)
            current_words += words
        if current:
            result.append(make_scene(
                " ".join(current), visual=scene.get("visual", ""),
                keywords=list(scene.get("keywords") or []),
            ))
    return result
