"""Static checks for the storyboard page structure.

No browser here: these pin the layout contract the user asked for
(sticky status bar, compact music picker, auto mode, voice preview)
so a future edit does not silently drop a piece.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_status_bar_is_sticky_and_at_top():
    html = read("Frontend", "storyboard.html")
    css = read("Frontend", "storyboard.css")
    assert 'id="status-bar"' in html
    # status lives in the sticky bar, before the settings panel,
    # not at the bottom of the page
    assert html.index('id="status"') < html.index('id="global-bar"')
    assert html.count('id="status"') == 1
    assert "#status-bar" in css and "position: sticky" in css


def test_music_picker_has_old_filters_compactly():
    html = read("Frontend", "storyboard.html")
    js = read("Frontend", "storyboard.js")
    for element_id in (
        "music-box", "use-music", "song-genre", "song-mood",
        "song-instrument", "song-artist", "song-title",
        "search-songs", "random-song", "song-results", "song-player",
    ):
        assert f'id="{element_id}"' in html, element_id
    # music picker sits in the voice/video panel, not the settings grid
    assert html.index('id="music-box"') > html.index("4. Voce")
    for endpoint in ("/songs/genres", "/songs/moods", "/songs/instruments"):
        assert endpoint in js


def test_auto_mode_and_voice_preview_exist():
    html = read("Frontend", "storyboard.html")
    js = read("Frontend", "storyboard.js")
    for element_id in ("auto-mode", "auto-delay", "auto-countdown",
                       "voice-preview", "voice-player"):
        assert f'id="{element_id}"' in html, element_id
    assert "maybeScheduleAuto" in js
    assert "noteUserActivity" in js
    assert "ttsoutput.mp3" in js


def test_auto_controls_live_in_sticky_bar():
    html = read("Frontend", "storyboard.html")
    bar = html[html.index('id="status-bar"'):html.index('id="global-bar"')]
    for element_id in ("auto-mode", "auto-delay", "auto-countdown"):
        assert f'id="{element_id}"' in bar, element_id


def test_voiceover_progress_message_not_truncated():
    main = read("Backend", "main.py")
    assert "narration[:60]" not in main
    assert "{scene_index + 1}/{len(narrated)}: {narration}" in main
    assert "TTS scenă" not in main


def test_clip_ranking_ui_exists():
    html = read("Frontend", "storyboard.html")
    js = read("Frontend", "storyboard.js")
    assert 'id="clip-enabled"' in html
    assert 'id="clip-status"' in html
    assert "/api/clip/status" in js
    assert "clip_score" in js
    assert "visual: scene.visual" in js
    assert "clip_enabled" in js


def test_user_action_stops_auto_mode():
    js = read("Frontend", "storyboard.js")
    assert "function stopAutoMode()" in js
    # generate + split + manual search stop auto instead of merely
    # restarting the countdown on the old project
    assert js.count("stopAutoMode();") >= 5
    assert 'box.checked = false' in js


def test_stale_searches_abandoned_on_new_project():
    js = read("Frontend", "storyboard.js")
    assert "projectGeneration" in js
    assert "generation !== projectGeneration" in js


def test_project_persists_in_localstorage_not_server():
    js = read("Frontend", "storyboard.js")
    assert "localStorage.setItem(PROJECT_STORAGE_KEY" in js
    assert "localStorage.getItem(PROJECT_STORAGE_KEY" in js
    # server only receives the project explicitly before voice/render
    assert js.count('apiPost("/api/project", project)') == 1
    assert 'fetch("/api/project")' not in js
    # a failed project upload must abort voice/render, never run them
    # on the stale project still sitting on the server
    assert js.count("if (!(await saveProject())) return false;") == 2
    # late script/split responses must not overwrite a newer action
    assert js.count("if (generation !== projectGeneration) return;") >= 3
