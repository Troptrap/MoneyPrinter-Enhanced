"""Central paths used by the backend.

Every path is absolute and anchored to this file's location, so the
server works no matter which directory it is started from. Previously
these were relative ("../temp" and friends), which only resolved
correctly when the working directory happened to be Backend/; started
from anywhere else, files such as the generated subtitles were written
to (or looked for in) the wrong place.
"""

import os

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)

TEMP_DIR = os.path.join(PROJECT_ROOT, "temp")
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "Frontend")
MEDIA_DIR = os.path.join(PROJECT_ROOT, "media")
SUBTITLES_DIR = os.path.join(PROJECT_ROOT, "subtitles")
MUSIC_DIR = os.path.join(PROJECT_ROOT, "music")

ENV_PATH = os.path.join(PROJECT_ROOT, ".env")
AUDIO_LIBRARY_PATH = os.path.join(BACKEND_DIR, "audiolibrary.json")
CLIENT_SECRETS_PATH = os.path.join(BACKEND_DIR, "client_secret.json")
