import edge_tts
import json
import os
import time

from paths import FRONTEND_DIR

VOICES_PATH = os.path.join(FRONTEND_DIR, "microsoft_voices.json")
# The voice catalogue changes rarely; refreshing it on every page load made
# the home page depend on the network (and 500 without it).
VOICES_MAX_AGE_SECONDS = 7 * 24 * 3600


def _voices_cache_fresh():
    try:
        return time.time() - os.path.getmtime(VOICES_PATH) < VOICES_MAX_AGE_SECONDS
    except OSError:
        return False


async def voices_list(force=False):
    """Refresh Frontend/microsoft_voices.json, at most once a week.

    Never raises: with a cached file the old list stays in use when the
    network fails; without one, an empty catalogue is written so the
    frontend fetch still succeeds and the page loads.
    """
    if not force and _voices_cache_fresh():
        return
    try:
        voicesdata = await edge_tts.list_voices()
    except Exception as exc:
        if os.path.exists(VOICES_PATH):
            print(f"[voices] Nu am putut actualiza lista de voci Edge ({exc}); "
                  "folosesc lista existentă.")
        else:
            print(f"[voices] Nu am putut obține lista de voci Edge ({exc}); "
                  "scriu o listă goală.")
            with open(VOICES_PATH, "w", encoding="utf-8") as f:
                json.dump({}, f)
        return
    obj = {}
    for voice in voicesdata:
        locale = voice["Locale"]
        if locale not in obj:
            obj[locale] = []
        obj[locale].append({voice["ShortName"]: voice["ShortName"].replace("Neural", "").replace(locale + "-", "")})
    with open(VOICES_PATH, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=4)
    print(f"[voices] Listă de voci Edge actualizată: {len(voicesdata)} voci.")


async def msft_tts(text, voice, file):
    print("Generating with Microsoft..")
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(file)
    print("Saved as: " + file)
