import os
import sys
import requests
import json
import g4f
import re
from requests.exceptions import RequestException
from edgevoice import voices_list, msft_tts
import gpt
from video import save_video, generate_subtitles, combine_videos, generate_video
from utils import clean_dir, concat_audio, process_music
from paths import (
    PROJECT_ROOT,
    TEMP_DIR,
    FRONTEND_DIR,
    MEDIA_DIR,
    SUBTITLES_DIR,
    MUSIC_DIR,
    ENV_PATH,
    AUDIO_LIBRARY_PATH,
    CLIENT_SECRETS_PATH,
)
from tiktokvoice import tiktok_tts
import gemini as gemini_live
from flask_cors import CORS
from termcolor import colored
from dotenv import load_dotenv
from youtube import upload_video
from apiclient.errors import HttpError
from flask import Flask, request, jsonify, send_from_directory
import fleep
import pydub
import uuid
import asyncio
import math
import shutil
import subprocess
from nltk.tokenize import sent_tokenize
from werkzeug import serving
import time
import nltk


def ensure_nltk_tokenizer():
    """Asigură datele tokenizerului înainte de primul sent_tokenize()."""
    for resource in ("punkt_tab", "punkt"):
        try:
            nltk.data.find(f"tokenizers/{resource}")
            return
        except LookupError:
            pass
    for resource in ("punkt_tab", "punkt"):
        try:
            if nltk.download(resource, quiet=True):
                return
        except Exception:
            pass
    raise RuntimeError(
        "Datele NLTK pentru sent_tokenize() lipsesc (punkt_tab / punkt). "
        "Rulează o dată: python -c \"import nltk; nltk.download('punkt_tab')\""
    )


ensure_nltk_tokenizer()

# Run from the project root no matter where the server was started from.
# All backend paths are absolute (see paths.py), but srt_equalizer
# rejects any file outside the current working directory as a "path
# traversal attempt", which is what broke subtitle generation when the
# server was started from Backend/ and subtitles lived in ../subtitles.
# Absolutize argv[0] first: Flask's debug reloader restarts the server
# as "python <argv[0]>", which would look for main.py in the project
# root after the chdir and fail to find it.
sys.argv[0] = os.path.abspath(sys.argv[0])
os.chdir(PROJECT_ROOT)


def disable_endpoint_logs():
    """Disable logs for requests to specific endpoints."""

    disabled_endpoints = ("/check_messages", "/songs/artists/")

    parent_log_request = serving.WSGIRequestHandler.log_request

    def log_request(self, *args, **kwargs):
        if not any(re.match(f"{de}$", self.path) for de in disabled_endpoints):
            parent_log_request(self, *args, **kwargs)

    serving.WSGIRequestHandler.log_request = log_request


# Load environment variables
load_dotenv(ENV_PATH)
disable_endpoint_logs()
# Set environment variables
# change_settings({"IMAGEMAGICK_BINARY": os.getenv("IMAGEMAGICK_BINARY")})
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY")
FLICKR_API_KEY = os.getenv("FLICKR_API_KEY")
UNSPLASH_API_KEY = os.getenv("UNSPLASH_ACCESS_KEY")
# Initialize Flask
app = Flask(__name__, static_folder=FRONTEND_DIR)
CORS(app)

app.config["UPLOAD_PATH"] = MEDIA_DIR
# Constants
HOST = "127.0.0.1"
PORT = 8080
GENERATING = False

# Create an in-memory message queue which will be used to update frontend
message_queue = ["Waiting.."]


def message_put(message):
    message_queue.append(message)
    print(f"[moneyprinter] {message}", flush=True)


def vlog(message):
    """Verbose terminal log for the storyboard flow."""
    print(f"[storyboard] {message}", flush=True)


def message_get():
    return message_queue[-1]


def _cancelled_response():
    return jsonify({"status": "error", "message": "Video generation was cancelled.", "data": []})


def _synthesize_sentence(sentence, voice, ttsengine, current_tts_path):
    """Synthesize one sentence with the selected TTS engine."""
    if ttsengine == "tiktok":
        tiktok_tts(sentence, voice, filename=current_tts_path)
    elif ttsengine == "microsoft":
        try:
            asyncio.run(msft_tts(sentence, voice, current_tts_path))
        except Exception as e:
            raise e
    elif ttsengine == "gemini":
        # Gemini Live writes WAV; the rest of the pipeline expects MP3.
        wav_path = current_tts_path + ".wav"
        gemini_live.tts_sync(sentence, wav_path, voice)
        pydub.AudioSegment.from_wav(wav_path).export(
            current_tts_path, format="mp3"
        )
        os.remove(wav_path)


def _fetch_media_json(url, headers=None):
    response = requests.get(url, headers=headers, timeout=30)
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 400:
        detail = ""
        if isinstance(data, dict):
            detail = "; ".join(
                str(e) for e in (data.get("errors") or [data.get("message", "")])
            )
        retry_after = response.headers.get("Retry-After", "")
        raise RuntimeError(
            f"HTTP {response.status_code}"
            + (f" retry-after={retry_after}" if retry_after.isdigit() else "")
            + (f": {detail}" if detail else "")
        )
    return data


def _media_urls(url, headers, extract):
    """GET a media-search URL and return the extracted URLs as JSON."""
    return jsonify(list(extract(_fetch_media_json(url, headers))))


def _load_songs():
    with open(AUDIO_LIBRARY_PATH) as f:
        return json.load(f)


def _distinct_field(field):
    songs = _load_songs()
    return {song[field] for song in songs.values()}


def _songs_where(predicate):
    songs = _load_songs()
    return [song for song in songs.values() if predicate(song)]
  
@app.route('/media-upload', methods=['POST'])
def upload_file():
  files = request.files.getlist('files')
  print(files)
  for uploaded_file in files:
    filename = os.path.basename(uploaded_file.filename)
    print(f"Saving file: {filename}")
    if filename != '':
        os.makedirs(MEDIA_DIR, exist_ok=True)
        uploaded_file.save(os.path.join(MEDIA_DIR, filename))
    with open(os.path.join(MEDIA_DIR, "list.json"), "r+") as f:
      try:
        data = json.load(f)  
      except json.JSONDecodeError:
        data = {}  
      data[filename] = filename  
      f.seek(0)  
      json.dump(data, f)
  return jsonify('Uploaded')


def generate_pexels_video_pairs(data):
    vids = {}
    for video in data.get("videos", []):
        video_files = video.get("video_files", [])
        # Download link: the HD variant, whatever its resolution. The old
        # https://www.pexels.com/video/<id>/download/ trick no longer works.
        hd_file = next(
            (
                video_file
                for video_file in video_files
                if video_file.get("quality") == "hd" and video_file.get("link")
            ),
            None,
        )
        if hd_file is None:
            continue
        big_url = hd_file["link"]
        small_url = video_files[0].get("link", "")
        pictures = video.get("video_pictures") or []
        thumb = pictures[0].get("picture", "") if pictures else ""
        vids[len(vids)] = {"big_url": big_url, "small_url": small_url, "thumb": thumb}
    return vids


def generate_pixabay_video_pairs(data):
    vids = {}
    for count, video in enumerate(data["hits"]):
        big_url = video["videos"]["large"]["url"]
        small_url = video["videos"]["tiny"]["url"]
        thumb = video["videos"]["tiny"]["thumbnail"]
        vids[count] = {"big_url": big_url, "small_url": small_url, "thumb": thumb}
    return vids


@app.route("/api/save-script", methods=["POST"])
def save_script():
    script = request.get_json()
    with open(os.path.join(FRONTEND_DIR, "script.json"), "w") as f:
        json.dump(script, f)
    if script:
        return jsonify("Script saved")
    else:
        return jsonify("Script empty")


@app.route("/api/generate-script", methods=["POST"])
def generate_script():
    # Set global variable
    global GENERATING
    GENERATING = True

    # Clean
    clean_dir(TEMP_DIR)
    clean_dir(SUBTITLES_DIR)
    message_put("Cleaned temporary files!")
    print(message_queue)

    # Parse JSON
    data = request.get_json()
    paragraph_number = int(data.get("paragraphNumber", 1))  # Default to 1 if not provided
    subtopic_number = int(data.get("subtopicNumber", 2))  # Default to 1 if not provided
    ai_model = data.get("aiModel")  # Get the AI model selected by the user
    g4f_model = data.get("g4fmodel")  # Get the AI model selected by the user

    # Get 'useMusic' from the request data and default to False if not provided

    # Print little information about the video which is to be generated
    print(colored("[Video to be generated]", "blue"))
    print(colored("   Subject: " + data["videoSubject"], "blue"))
    print(colored("   AI Model: " + ai_model, "blue"))  # Print the AI model being used

    if not GENERATING:
        return _cancelled_response()

    print(f"Subtopics: {subtopic_number}")
    outline = gpt.generate_outline(data["videoSubject"], subtopic_number, ai_model, g4f_model)
    print(outline)
    scriptjson = {}
    scriptjson[0] = {
        "title": "Intro",
        "text": gpt.generate_intro_from_outline(data["videoSubject"], outline, ai_model, g4f_model),
    }
    script = ""
    for count, subtopic in enumerate(outline, start=1):
        if not GENERATING:
            return _cancelled_response()
        print("Sleep 2 sec")
        time.sleep(2)
        print("Waking up")
        subtopicscript = gpt.generate_script_from_outline(
            data["videoSubject"], outline, subtopic, paragraph_number, ai_model, g4f_model
        )
        script += "<p>" + subtopicscript + "</p>"
        innerjson = {"title": subtopic, "text": subtopicscript}
        scriptjson[count] = innerjson
        if count == len(outline):
            scriptjson[len(outline) + 1] = {
                "title": "Outro",
                "text": gpt.generate_outro_from_outline(data["videoSubject"], outline, ai_model, g4f_model),
            }

        print(scriptjson)
        
    #Here we do some file mess, need to rethink this later    
    with open(os.path.join(TEMP_DIR, "script.json"), "w") as f:
      json.dump(scriptjson,f)
    script_text = ''
    for part in scriptjson:
      script_text += scriptjson[part]['text']
    print(script_text)
          
    message_put("Script generated")

    # Split script into sentences

    return jsonify(scriptjson)


@app.route("/generate-voiceover", methods=["POST"])
def generate_voiceover():
    GENERATING = True
    data = request.get_json()
    with open(os.path.join(TEMP_DIR, "script.json"), "r") as f:
      scriptjson = json.load(f)
    
    #script = data["script"]
    use_music = data.get("useMusic", False)
    voice = data["voice"]
    voice_prefix = voice[:2]
    ttsengine = data["ttsengine"]
    
    paths = []
    fcount = 1
    prev_part_end = 0
    for part in scriptjson:
      paragraph = scriptjson[part]['text']
      sentences = sent_tokenize(paragraph)
      scriptjson[part]['start'] = prev_part_end
      # Remove empty strings
      sentences = list(filter(lambda x: x != "", sentences))
      # Generate TTS for every sentence
      for sentence in sentences:
          if not GENERATING:
              return _cancelled_response()
          current_tts_path = os.path.abspath(os.path.join(TEMP_DIR, f"{fcount}.mp3"))
          message_put(f"TTS: {sentence}")
          _synthesize_sentence(sentence, voice, ttsengine, current_tts_path)
  
          this_audio_duration = pydub.AudioSegment.from_mp3(current_tts_path).duration_seconds * 1000
          prev_part_end += this_audio_duration
          if sentence==sentences[-1]:
            scriptjson[part]['end'] = prev_part_end
            
            
            
          
          paths.append(current_tts_path)
          fcount += 1

    with open(os.path.join(TEMP_DIR, "script.json"), "w") as f:
      json.dump(scriptjson, f)
    # Combine all TTS files
    concat_audio(paths)
    message_put("Voiceover generated")
    tts_path = os.path.join(FRONTEND_DIR, "ttsoutput.mp3")
    try:
        subtitles_path = generate_subtitles(
            audio_path=tts_path, sentences=sentences, audio_clips=paths, voice=voice_prefix
        )
        with open(subtitles_path, 'r') as src:
          subs = src.read()
        with open(os.path.join(FRONTEND_DIR, "script.srt"), 'w') as dst:
          dst.write(subs)
          
    except Exception as e:
        print(colored(f"[-] Error generating subtitles: {e}", "red"))
        subtitles_path = None
        
    if use_music:
        music_file = os.path.join(MUSIC_DIR, os.path.basename(data["bgSong"]))
        print("Processing music File: " + music_file)
        process_music(music_file)
        message_put("Audio generation complete")
    return jsonify(tts_path)


@app.route("/generate-sample", methods=["POST"])
def generate_sample():
    """Voice preview for any TTS engine, so the choice is heard before
    generating the whole video. Writes Frontend/sample.mp3."""
    data = request.get_json(silent=True) or {}
    script = (data.get("script") or "").strip()
    voice = (data.get("voice") or "").strip()
    ttsengine = data.get("ttsengine") or "microsoft"
    if not script or not voice:
        return jsonify({"error": "Lipsește textul mostrei sau vocea."}), 400
    sentences = [s for s in sent_tokenize(script) if s.strip()]
    if not sentences:
        return jsonify({"error": "Textul mostrei este gol."}), 400
    vlog(f"Mostră voce: motor={ttsengine} voce={voice} propoziții={len(sentences)}")
    try:
        os.makedirs(TEMP_DIR, exist_ok=True)
        paths = []
        for fcount, sentence in enumerate(sentences, start=1):
            current_tts_path = os.path.abspath(
                os.path.join(TEMP_DIR, f"sample_{fcount}.mp3"))
            _synthesize_sentence(sentence, voice, ttsengine, current_tts_path)
            paths.append(current_tts_path)
        combined_audio = pydub.AudioSegment.empty()
        for path in paths:
            combined_audio += pydub.AudioSegment.from_file(path)
        sample_path = os.path.join(FRONTEND_DIR, "sample.mp3")
        combined_audio.export(sample_path, format="mp3")
    except Exception as exc:
        vlog(f"Mostra de voce a eșuat ({ttsengine}/{voice}): {exc}")
        return jsonify({"error": f"Generarea mostrei a eșuat: {exc}"}), 502
    return jsonify({"ok": True, "sample_url": "sample.mp3"})


def _available_g4f_models():
    """Model names whose provider actually resolves in the installed g4f.

    g4f.Model.__all__() also lists models mapped to providers that no
    longer exist (e.g. mixtral-8x7b -> Together), which then fail with
    ProviderNotFoundError at generation time. Keep only the models that
    g4f itself can resolve, excluding those whose providers are all
    explicitly marked as not working. If the resolver cannot be
    imported, fall back to the unfiltered list rather than an empty one.
    """
    names = [name for name in g4f.Model.__all__() if name]
    try:
        from g4f.client.service import get_model_and_provider
    except Exception:
        return names
    resolved = []
    resolved_without_auth = []
    for name in names:
        try:
            _, provider = get_model_and_provider(name, None, logging=False)
        except TypeError:
            try:
                _, provider = get_model_and_provider(name, None)
            except Exception:
                continue
        except Exception:
            continue
        providers = getattr(provider, "providers", None)
        if not isinstance(providers, (list, tuple)):
            providers = [provider]
        # Exclude only when every provider is explicitly not working;
        # a missing "working" attribute (or a provider given as a plain
        # string) counts as unknown and keeps the model.
        if providers and all(
            getattr(item, "working", None) is False for item in providers
        ):
            continue
        resolved.append(name)
        if not providers or not all(
            getattr(item, "needs_auth", False) for item in providers
        ):
            resolved_without_auth.append(name)
    return resolved_without_auth or resolved


@app.route("/g4f-models", methods=["GET"])
def g4f_models_list():
    return jsonify(_available_g4f_models())


@app.route("/check_messages")
def check_messages():
    # Check if there's a message in the queue (non-blocking)
    message = message_get()
    if message:
        return jsonify(message)
    else:
        return jsonify("Waiting..")  # No content


@app.route("/pexels/photo/search/<term>", methods=["GET"])
def search_pexels_photos(term):
    url = "https://api.pexels.com/v1/search?query=" + term
    headers = {"Authorization": PEXELS_API_KEY}
    return _media_urls(url, headers, lambda data: (photo["src"]["original"] for photo in data["photos"]))


@app.route("/pexels/photo/search/", methods=["GET"])
def random_pexels_photos():
    url = "https://api.pexels.com/v1/curated"
    headers = {"Authorization": PEXELS_API_KEY}
    return _media_urls(url, headers, lambda data: (photo["src"]["original"] for photo in data["photos"]))


@app.route("/pexels/video/search/", methods=["GET"])
def pexels_search_random():
    url = "https://api.pexels.com/videos/popular"
    headers = {"Authorization": PEXELS_API_KEY}
    urls = dict(generate_pexels_video_pairs(_fetch_media_json(url, headers)))
    return urls


@app.route("/pexels/video/search/<term>", methods=["GET"])
def search_pexels_videos(term, orientation=None):
    url = "https://api.pexels.com/videos/search?query=" + term
    headers = {"Authorization": PEXELS_API_KEY}
    orientation = request.args.get("orientation")
    if orientation:
        url = url + f"&orientation={orientation}"
    urls = dict(generate_pexels_video_pairs(_fetch_media_json(url, headers)))
    return urls


@app.route("/pixabay/photo/search/<term>", methods=["GET"])
def search_pixabay_photos(term):
    url = f"https://pixabay.com/api/?key={PIXABAY_API_KEY}&q={term}"
    return _media_urls(url, None, lambda data: (photo["largeImageURL"] for photo in data["hits"]))


@app.route("/pixabay/photo/search/", methods=["GET"])
def random_pixabay_photos():
    url = f"https://pixabay.com/api/?key={PIXABAY_API_KEY}&per_page=15"
    return _media_urls(url, None, lambda data: (photo["largeImageURL"] for photo in data["hits"]))


@app.route("/pixabay/video/search/<term>", methods=["GET"])
def search_pixabay_videos(term):
    url = f"https://pixabay.com/api/videos/?key={PIXABAY_API_KEY}&q={term}"
    data = _fetch_media_json(url)
    print(data)
    urls = generate_pixabay_video_pairs(data)
    return jsonify(urls)


@app.route("/pixabay/video/search/", methods=["GET"])
def random_pixabay_videos():
    url = f"https://pixabay.com/api/videos/?key={PIXABAY_API_KEY}&per_page=15"
    urls = generate_pixabay_video_pairs(_fetch_media_json(url))
    return jsonify(urls)


@app.route("/unsplash/photo/search/", methods=["GET"])
def random_unsplash_photos():
    url = f"https://api.unsplash.com/photos/random?count=15&client_id={UNSPLASH_API_KEY}"
    return _media_urls(url, None, lambda data: (photo["urls"]["full"] for photo in data))


@app.route("/unsplash/photo/search/<term>", methods=["GET"])
def search_unsplash_photos(term):
    url = f"https://api.unsplash.com/search/photos?page=1&per_page=15&query={term}&client_id={UNSPLASH_API_KEY}"
    return _media_urls(url, None, lambda data: (photo["urls"]["full"] for photo in data["results"]))


@app.route("/flickr/photo/search/<term>", methods=["GET"])
def search_flickr_photos(term):
    term = term.replace(" ", ",")
    url = f"https://api.flickr.com/services/rest/?method=flickr.photos.search&api_key={FLICKR_API_KEY}&tags={term}&tag_mode=all&license=4,5,6,7&per_page=15&format=json&nojsoncallback=1"
    return _media_urls(
        url,
        None,
        lambda data: (
            f"https://live.staticflickr.com/{photo['server']}/{photo['id']}_{photo['secret']}_b.jpg"
            for photo in data["photos"]["photo"]
        ),
    )


@app.route("/flickr/photo/search/", methods=["GET"])
def random_flickr_photos():
    url = f"https://api.flickr.com/services/rest/?method=flickr.interestingness.getList&api_key={FLICKR_API_KEY}&per_page=15&format=json&nojsoncallback=1"
    return _media_urls(
        url,
        None,
        lambda data: (
            f"https://live.staticflickr.com/{photo['server']}/{photo['id']}_{photo['secret']}_b.jpg"
            for photo in data["photos"]["photo"]
        ),
    )


@app.route("/songs/download/<songid>", methods=["GET"])
def grabSongs(songid):
    base_path = MUSIC_DIR
    songfile = songid + ".mp3"

    fullpath = os.path.normpath(os.path.join(base_path, songfile))
    print(fullpath)
    if os.path.commonpath([fullpath, base_path]) != base_path:
        raise Exception("not allowed")

    if os.path.exists(fullpath):
        return jsonify({"downloaded": "true", "filename": f"music/{songfile}"})
    else:
        songurl = "http://docs.google.com/uc?export=open&id=" + songid

        try:
            response = requests.get(songurl, stream=True)
            response.raise_for_status()  # Raise an exception for error status codes

            with open(fullpath, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):  # Download in chunks
                    if chunk:  # Filter out keep-alive new chunks
                        f.write(chunk)

            return jsonify({"downloaded": "true", "filename": f"music/{songfile}"})

        except requests.exceptions.RequestException as err:
            print(f"Error downloading song: {err}")
            return jsonify({"downloaded": "false"})


@app.route("/songs/artists", methods=["GET"])
def get_all_artists():
    # Filter for artists names
    return jsonify(list(_distinct_field("artist")))


@app.route("/songs/titles", methods=["GET"])
def get_all_titles():
    # Filter for artists names
    return jsonify(list(_distinct_field("title")))


@app.route("/songs/moods", methods=["GET"])
def get_all_moods():
    # Filter for artists names
    songs = _load_songs()
    filtered_songs = {song["mood"] for song in songs.values() if song["mood"] is not None}
    return jsonify(list(filtered_songs))


@app.route("/songs/genres", methods=["GET"])
def get_all_genres():
    # Filter for artists names
    return jsonify(list(_distinct_field("genre")))


@app.route("/songs/instruments", methods=["GET"])
def get_all_instruments():
    songs = _load_songs()
    filtered_songs = {instrument.lower() for song in songs.values() for instrument in song["instruments"]}
    return jsonify(list(filtered_songs))


@app.route("/songs", methods=["GET"])
def get_all_tracks():
    # Get the parameters from the query string
    songs = _load_songs()
    artist = request.args.get("artist")
    title = request.args.get("title")
    mood = request.args.get("mood")
    genre = request.args.get("genre")
    instrument = request.args.get("instrument")

    filtered_songs = {}
    for key, song in songs.items():
        if (
            (artist is None or artist.lower() in song["artist"].lower())
            and (title is None or title.lower() in song["title"].lower())
            and (mood is None or song["mood"] is not None and song["mood"].lower() == mood.lower())
            and (genre is None or genre.lower() in song["genre"].lower())
            and (instrument is None or any(instrument.lower() in item.lower() for item in song["instruments"]))
        ):
            filtered_songs[key] = song

    return jsonify(filtered_songs)


# A route for getting songs by a specific artist
@app.route("/songs/artist/<artist>")
def get_songs_by_artist(artist):
    # Filter the songs by the artist name
    filtered_songs = _songs_where(lambda song: artist.lower() in song["artist"].lower())
    # Return the filtered songs as a JSON response
    return jsonify(filtered_songs)


# A route for getting songs by a specific artist
@app.route("/songs/title/<title>")
def get_songs_by_title(title):
    # Filter the songs by the title
    filtered_songs = _songs_where(lambda song: title.lower() in song["title"].lower())
    # Return the filtered songs as a JSON response
    return jsonify(filtered_songs)


# A route for getting songs by a specific mood
@app.route("/songs/mood/<mood>")
def get_songs_by_mood(mood):
    # Filter the songs by mood
    filtered_songs = _songs_where(lambda song: song["mood"] is not None and song["mood"] == mood)
    # Return the filtered songs as a JSON response
    return jsonify(filtered_songs)


# A route for getting songs by a specific genre
@app.route("/songs/genre/<genre>")
def get_songs_by_genre(genre):
    # Filter the songs by the genre
    filtered_songs = _songs_where(lambda song: genre.lower() in song["genre"].lower())
    # Return the filtered songs as a JSON response
    return jsonify(filtered_songs)


# A route for getting songs by a specific instrument
@app.route("/songs/instrument/<instrument>")
def get_songs_by_instrument(instrument):
    # Filter the songs by the instrument name
    songs = _load_songs()
    filtered_songs = (
        song for song in songs.values() for item in song["instruments"] if instrument.lower() in item.lower()
    )

    # Return the filtered songs as a JSON response
    return jsonify(list(filtered_songs))


@app.route("/<path:path>")
def serve_page(path):
    return send_from_directory(app.static_folder, path)


@app.route("/music/<path>")
def serve_music(path):
    return send_from_directory(MUSIC_DIR, path)


@app.route("/media/<path>")
def serve_media(path):
    return send_from_directory(MEDIA_DIR, path)

@app.route("/temp/<path>")
def serve_temp(path):
    return send_from_directory(TEMP_DIR, path)


@app.route("/grabmedia", methods=["POST"])
def grabmedia():
    data = request.get_json()
    url = data["url"]
    with open(os.path.join(MEDIA_DIR, "list.json")) as f:
        files = json.loads(f.read())
        if url not in files.keys():
            try:
                with requests.get(url, stream=True) as r:
                    # Generate UUID
                    uuid_hex = uuid.uuid4().hex

                    # Download content
                    r.raise_for_status()  # Raise an exception for failed downloads
                    content = b""
                    for chunk in r.iter_content(1024):
                        content += chunk

                    # Use fleep to determine extension
                    info = fleep.get(content[:128])  # Read first 128 bytes
                    extension = info.extension[0] if info.extension else ""  # Get first extension

                    # Save file with extension
                    with open(os.path.join(MEDIA_DIR, f"{uuid_hex}.{extension}"), "wb") as f:
                        f.write(content)

                    with open(os.path.join(MEDIA_DIR, "list.json")) as f:
                        files = json.loads(f.read())

                    files[url] = f"{uuid_hex}.{extension}"
                    print(files)
                    with open(os.path.join(MEDIA_DIR, "list.json"), "w") as f:
                        json.dump(files, f)
            except RequestException as e:
                print(e)

        return jsonify({"downloaded": "true"})


@app.route("/")
def home():
    asyncio.run(voices_list())
    message_put("Loaded app")

    return send_from_directory(app.static_folder, "index.html")


# Generation Endpoint
@app.route("/api/generate", methods=["POST"])
def generate():
    # Set global variable
    global GENERATING
    GENERATING = True

    # Clean
    clean_dir(TEMP_DIR)
    clean_dir(SUBTITLES_DIR)
    message_put("Cleaned temporary files!")
    print(message_queue)

    # Parse JSON
    data = request.get_json()
    paragraph_number = int(data.get("paragraphNumber", 1))  # Default to 1 if not provided
    ai_model = data.get("aiModel")  # Get the AI model selected by the user
    g4f_model = data.get("g4fmodel")  # Get the AI model selected by the user

    subtitles_position = data.get("subtitlesPosition")  # Position of the subtitles in the video

    # Get 'useMusic' from the request data and default to False if not provided
    use_music = data.get("useMusic", False)

    # Get 'automateYoutubeUpload' from the request data and default to False if not provided
    automate_youtube_upload = data.get("automateYoutubeUpload", False)

    # Print little information about the video which is to be generated
    print(colored("[Video to be generated]", "blue"))
    print(colored("   Subject: " + data["videoSubject"], "blue"))
    print(colored("   AI Model: " + ai_model, "blue"))  # Print the AI model being used
    print(colored("   Custom Prompt: " + data["customPrompt"], "blue"))  # Print the AI model being used
    if not GENERATING:
        return _cancelled_response()

    voice = data["voice"]
    ttsengine = data["ttsengine"]
    voice_prefix = voice[:2]
    vformat = data["format"]
    print(colored("Chosen format: " + vformat, "yellow"))

    if not voice:
        print(colored('[!] No voice was selected. Defaulting to "en_us_001"', "yellow"))
        voice = "en_us_001"
        voice_prefix = voice[:2]
    script = gpt.generate_script(
        data["videoSubject"], paragraph_number, ai_model, voice, data["customPrompt"], g4f_model
    )  # Pass the AI model to the script generation
    print(script)
    message_put("Script generated")
    time.sleep(2)
    message_put(f"Script text: {script}")
    # Generate search terms
    search_terms = gpt.get_search_terms(data["videoSubject"], paragraph_number, script, ai_model, g4f_model)
    message_put("Search terms generated")
    # Split script into sentences
    sentences = sent_tokenize(script)
    print(sentences)
    # Remove empty strings
    sentences = list(filter(lambda x: x != "", sentences))
    paths = []
    fcount = 1
    # Generate TTS for every sentence
    for sentence in sentences:
        if not GENERATING:
            return _cancelled_response()
        current_tts_path = os.path.abspath(os.path.join(TEMP_DIR, f"{fcount}.mp3"))
        _synthesize_sentence(sentence, voice, ttsengine, current_tts_path)

        paths.append(current_tts_path)
        fcount += 1

        # Combine all TTS files
    message_put("Voiceover generated")
    concat_audio(paths)

    tts_path = os.path.join(FRONTEND_DIR, "ttsoutput.mp3")
    try:
        subtitles_path = generate_subtitles(
            audio_path=tts_path, sentences=sentences, audio_clips=paths, voice=voice_prefix
        )
    except Exception as e:
        print(colored(f"[-] Error generating subtitles: {e}", "red"))
        subtitles_path = None

    message_put("Subtitles generated")
    if use_music:
        music_file = os.path.join(MUSIC_DIR, os.path.basename(data["bgSong"]))
        print("Processing music File: " + music_file)
        process_music(music_file)
        message_put("Audio generation complete")

    ttsoutput_duration = pydub.AudioSegment.from_mp3(tts_path).duration_seconds

    video_urls = []

    for search_term in search_terms:
        if not GENERATING:
            return _cancelled_response()

        found_urls = search_pexels_videos(search_term)
        # Check for duplicates
        print(found_urls)
        for index, video in enumerate(found_urls):
            url = found_urls[index]["big_url"]
            if url not in video_urls:
                video_urls.append(url)
                print(url)
                break

    # Check if video_urls is empty
    if not video_urls:
        print(colored("[-] No videos found to download.", "red"))
        return jsonify(
            {
                "status": "error",
                "message": "No videos found to download.",
                "data": [],
            }
        )
    # Define video_paths
    video_paths = []

    # Let user know
    print(colored(f"[+] Downloading {len(video_urls)} videos...", "blue"))
    message_put("Downloading videos..")
    # Save the videos
    for count, video_url in enumerate(video_urls, start=1):
        if not GENERATING:
            return _cancelled_response()
        try:
            saved_video_path = save_video(video_url, count)
            video_paths.append(saved_video_path)
        except Exception:
            print(colored(f"[-] Could not download video: {video_url}", "red"))

    # Let user know
    print(colored("[+] Videos downloaded!", "green"))
    message_put("Videos downloaded")
    # Let user know
    print(colored("[+] Script generated!\n", "green"))

    combined = combine_videos(video_paths, ttsoutput_duration, vformat)
    message_put("Clips combined")
    # Put everything together
    try:
        final_video_path = generate_video(combined, tts_path, subtitles_path, subtitles_position)
    except Exception as e:
        print(colored(f"[-] Error generating final video: {e}", "red"))
        final_video_path = None

    message_put("Video generation complete")
    # Define metadata for the video, we will display this to the user, and use it for the YouTube upload
    title, description, keywords = gpt.generate_metadata(data["videoSubject"], script, ai_model, g4f_model)

    print(colored("[-] Metadata for YouTube upload:", "blue"))
    print(colored("   Title: ", "blue"))
    print(colored(f"   {title}", "blue"))
    print(colored("   Description: ", "blue"))
    print(colored(f"   {description}", "blue"))
    print(colored("   Keywords: ", "blue"))
    print(colored(f"  {', '.join(keywords)}", "blue"))

    if automate_youtube_upload:
        # Start Youtube Uploader
        # Check if the CLIENT_SECRETS_FILE exists
        client_secrets_file = CLIENT_SECRETS_PATH
        SKIP_YT_UPLOAD = False
        if not os.path.exists(client_secrets_file):
            SKIP_YT_UPLOAD = True
            print(colored("[-] Client secrets file missing. YouTube upload will be skipped.", "yellow"))
            print(
                colored(
                    "[-] Please download the client_secret.json from Google Cloud Platform and store this inside the /Backend directory.",
                    "red",
                )
            )

        # Only proceed with YouTube upload if the toggle is True  and client_secret.json exists.
        if not SKIP_YT_UPLOAD:
            # Choose the appropriate category ID for your videos
            video_category_id = "28"  # Science & Technology
            privacyStatus = "private"  # "public", "private", "unlisted"
            video_metadata = {
                "video_path": os.path.abspath(final_video_path),
                "title": title,
                "description": description,
                "category": video_category_id,
                "keywords": ",".join(keywords),
                "privacyStatus": privacyStatus,
            }

            # Upload the video to YouTube
            try:
                # Unpack the video_metadata dictionary into individual arguments
                video_response = upload_video(
                    video_path=video_metadata["video_path"],
                    title=video_metadata["title"],
                    description=video_metadata["description"],
                    category=video_metadata["category"],
                    keywords=video_metadata["keywords"],
                    privacy_status=video_metadata["privacyStatus"],
                )
                print(f"Uploaded video ID: {video_response.get('id')}")
                message_put(f"Uploaded video ID: {video_response.get('id')}")
            except HttpError as e:
                print(f"An HTTP error {e.resp.status} occurred:\n{e.content}")

    # Let user know
    print(colored(f"[+] Video generated: {final_video_path}!", "green"))

    # Stop FFMPEG processes
    if os.name == "nt":
        # Windows
        os.system("taskkill /f /im ffmpeg.exe")
    else:
        # Other OS
        os.system("pkill -f ffmpeg")

    GENERATING = False

    # Return JSON
    return jsonify(
        {
            "status": "success",
            "message": "Video generated! See MoneyPrinter/Frontend/output.mp4 for result.",
            "data": final_video_path,
        }
    )


@app.route("/api/cancel", methods=["POST"])
def cancel():
    print(colored("[!] Received cancellation request...", "yellow"))

    global GENERATING
    GENERATING = False

    return jsonify({"status": "success", "message": "Cancelled video generation."})


# --- Storyboard flow (scenes) ----------------------------------------------
# New flow alongside the legacy automatic one: editable script -> scenes
# -> storyboard selection -> per-scene voice -> per-scene render.
# Single source of truth: temp/project.json.

import scenes as _scenes
import media_search as _media_search
from video import combine_scenes, write_subtitles_from_timings

PROJECT_PATH = os.path.join(TEMP_DIR, "project.json")
_media_search.configure_cache(os.path.join(TEMP_DIR, "media_cache.json"))


def _load_project():
    if not os.path.exists(PROJECT_PATH):
        return None
    with open(PROJECT_PATH) as f:
        return json.load(f)


def _save_project(project):
    os.makedirs(TEMP_DIR, exist_ok=True)
    with open(PROJECT_PATH, "w") as f:
        json.dump(project, f)
    return project


@app.route("/api/project", methods=["GET"])
def get_project():
    project = _load_project()
    if project is None:
        return jsonify({"error": "Niciun proiect salvat încă."}), 404
    return jsonify(project)


@app.route("/api/project", methods=["POST"])
def save_project():
    project = request.get_json() or {}
    _save_project(project)
    return jsonify({"ok": True})


@app.route("/api/script/generate", methods=["POST"])
def storyboard_generate_script():
    data = request.get_json() or {}
    vlog(f"Generare script: subiect={data.get('subject')!r} "
         f"durata={data.get('target_seconds', 60)}s model={data.get('aiModel')}")
    try:
        script = gpt.generate_script_text(
            data.get("subject", ""),
            int(data.get("target_seconds", 60)),
            data.get("aiModel"),
            data.get("g4fmodel"),
        )
    except Exception as e:
        vlog(f"Generare script EȘUATĂ: {e}")
        return jsonify({"error": str(e)}), 502
    vlog(f"Script generat: {len(script.split())} cuvinte")
    return jsonify({"script": script})


@app.route("/api/scenes/split", methods=["POST"])
def storyboard_split_scenes():
    data = request.get_json() or {}
    script = (data.get("script") or "").strip()
    if not script:
        return jsonify({"error": "Scriptul este gol."}), 400
    vlog(f"Împărțire în scene: {len(script.split())} cuvinte, "
         f"model={data.get('aiModel')}, țintă={data.get('target_scene_seconds', 7)}s/scenă")
    scenes, source = gpt.split_script_into_scenes(
        script,
        data.get("aiModel"),
        data.get("g4fmodel"),
        int(data.get("target_scene_seconds", _scenes.DEFAULT_TARGET_SCENE_SECONDS)),
    )
    vlog(f"Scene create: {len(scenes)} (sursă: {source})")
    for i, scene in enumerate(scenes, 1):
        vlog(f"  scena {i}: ~{scene.get('est_duration', 0)}s "
             f"keywords={scene.get('keywords')} | {scene.get('narration', '')[:70]}")
    return jsonify({"scenes": scenes, "source": source})


@app.route("/api/scenes/keywords", methods=["POST"])
def storyboard_scene_keywords():
    data = request.get_json() or {}
    vlog(f"Regenerare keywords: model={data.get('aiModel')} "
         f"evită={len(data.get('avoid') or [])} seturi")
    try:
        sets = gpt.generate_scene_keywords(
            data.get("narration", ""),
            data.get("visual", ""),
            data.get("avoid") or [],
            data.get("aiModel"),
            data.get("g4fmodel"),
        )
    except Exception as e:
        vlog(f"Regenerare keywords EȘUATĂ: {e}")
        return jsonify({"error": str(e)}), 502
    vlog(f"Keywords noi: {sets}")
    return jsonify({"keyword_sets": sets})


@app.route("/api/media/search", methods=["POST"])
def storyboard_media_search():
    data = request.get_json() or {}
    vlog(f"Căutare media: keywords={data.get('keywords')} "
         f"surse={data.get('sources')} tip={data.get('type', 'video')}")
    candidates, errors = _media_search.search_media(
        keywords=data.get("keywords") or [],
        sources=data.get("sources") or ["pexels", "pixabay"],
        media_type=data.get("type", "video"),
        orientation=data.get("orientation"),
        per_keyword=int(data.get("per_keyword", 8)),
        fetch_json=_fetch_media_json,
        keys={
            "pexels": PEXELS_API_KEY,
            "pixabay": PIXABAY_API_KEY,
            "unsplash": UNSPLASH_API_KEY,
            "flickr": FLICKR_API_KEY,
        },
        scene_duration=data.get("scene_duration"),
    )
    by_source = {}
    for candidate in candidates:
        by_source[candidate["source"]] = by_source.get(candidate["source"], 0) + 1
    vlog(f"Căutare gata: {len(candidates)} candidați {by_source}"
         + (f" | erori: {errors}" if errors else ""))
    if candidates:
        # Preselection happens in the UI (first video, photo only on an
        # explicit photo search or when no video exists); log both the
        # top-scored candidate and the first video so they are not
        # confused when a photo outscores every video.
        top = candidates[0]
        vlog(f"  top candidat: {top['source']} {top['type']} "
             f"scor={top.get('score')} {top.get('title', '')[:60]}")
        first_video = next(
            (c for c in candidates if c["type"] == "video"), None
        )
        if first_video is not None and first_video is not top:
            vlog(f"  primul video (preselecția UI la căutare mixtă): "
                 f"{first_video['source']} scor={first_video.get('score')} "
                 f"{first_video.get('title', '')[:60]}")
    return jsonify({"candidates": candidates, "errors": errors})


@app.route("/api/project/voiceover", methods=["POST"])
def storyboard_voiceover():
    data = request.get_json() or {}
    project = _load_project()
    if not project or not project.get("scenes"):
        return jsonify({"error": "Nu există scene. Împarte scriptul în scene întâi."}), 400
    voice = data.get("voice") or "Zephyr"
    ttsengine = data.get("ttsengine") or "gemini"
    try:
        pause_seconds = float(data.get("pause_seconds", 1.5))
    except (TypeError, ValueError):
        pause_seconds = 1.5
    pause_seconds = max(0.0, min(pause_seconds, 5.0))
    settings = project.setdefault("settings", {})
    settings.update({
        "voice": voice, "ttsengine": ttsengine,
        "pause_seconds": pause_seconds,
    })

    audio_dir = os.path.join(TEMP_DIR, "scene_audio")
    os.makedirs(audio_dir, exist_ok=True)
    audio_paths = []
    subtitle_entries = []
    cursor = 0.0
    # Silence between scenes; background music is mixed over the whole
    # track afterwards, so it keeps playing through the pauses.
    silence_path = os.path.join(audio_dir, "silence.mp3")
    if pause_seconds > 0:
        pydub.AudioSegment.silent(
            duration=int(pause_seconds * 1000)
        ).export(silence_path, format="mp3")
    narrated = [s for s in project["scenes"] if s.get("narration", "").strip()]
    vlog(f"Voce: {len(narrated)} scene, motor={ttsengine}, voce={voice}, "
         f"pauză între scene={pause_seconds}s, muzică={bool(data.get('use_music'))}")
    try:
        for scene_index, scene in enumerate(narrated):
            narration = scene.get("narration", "").strip()
            if not narration:
                continue
            # Mesaj complet, netrunchiat: caseta de progres deruleaza
            # automat, deci textul lung nu ocupa ecranul.
            message_put(
                f"TTS scenă {scene_index + 1}/{len(narrated)}: {narration}"
            )
            if ttsengine == "gemini":
                # One Live session per scene; sentence timings estimated
                # proportionally inside the scene.
                scene_path = os.path.join(audio_dir, f"{scene['id']}.mp3")
                _synthesize_sentence(narration, voice, ttsengine, scene_path)
                duration = pydub.AudioSegment.from_mp3(scene_path).duration_seconds
                sentences = [s for s in sent_tokenize(narration) if s.strip()]
                total_chars = sum(len(s) for s in sentences) or 1
                start = cursor
                for sentence in sentences:
                    share = duration * len(sentence) / total_chars
                    subtitle_entries.append((start, start + share, sentence))
                    start += share
                audio_paths.append(scene_path)
            else:
                duration = 0.0
                sentences = [s for s in sent_tokenize(narration) if s.strip()]
                for i, sentence in enumerate(sentences):
                    sentence_path = os.path.join(
                        audio_dir, f"{scene['id']}_{i}.mp3"
                    )
                    _synthesize_sentence(sentence, voice, ttsengine, sentence_path)
                    sentence_duration = pydub.AudioSegment.from_mp3(
                        sentence_path
                    ).duration_seconds
                    subtitle_entries.append(
                        (cursor + duration, cursor + duration + sentence_duration,
                         sentence)
                    )
                    duration += sentence_duration
                    audio_paths.append(sentence_path)
            pause_after = (
                pause_seconds if scene_index < len(narrated) - 1 else 0.0
            )
            scene["audio"] = {
                "start": round(cursor, 3),
                "end": round(cursor + duration, 3),
                "duration": round(duration, 3),
                "pause_after": pause_after,
            }
            scene["est_duration"] = round(duration, 2)
            vlog(f"  scena {scene_index + 1}/{len(narrated)}: {duration:.2f}s"
                 f" + pauză {pause_after}s")
            cursor += duration
            if pause_after > 0:
                audio_paths.append(silence_path)
                cursor += pause_after
    except Exception as e:
        vlog(f"Generare voce EȘUATĂ: {e}")
        return jsonify({"error": f"Generarea vocii a eșuat: {e}"}), 502

    if not audio_paths:
        return jsonify({"error": "Nicio scenă cu narațiune."}), 400
    tts_path = concat_audio(audio_paths)
    subtitles_path = write_subtitles_from_timings(subtitle_entries)
    project["audio_path"] = tts_path
    project["subtitles_path"] = subtitles_path

    if data.get("use_music") and data.get("bgSong"):
        music_file = os.path.join(MUSIC_DIR, os.path.basename(data["bgSong"]))
        if os.path.exists(music_file):
            message_put("Mixare muzică de fundal...")
            process_music(music_file)
        settings.update({"use_music": True, "bg_song": data["bgSong"]})

    _save_project(project)
    message_put("Voce generată")
    return jsonify({"ok": True, "project": project})


def _fetch_clip_segment(url, seconds, part_path):
    """Fetch only the first `seconds` of a remote video via ffmpeg.

    Rendering always uses a clip from its start, cut to the scene quota,
    so for a long Archive.org file the rest is dead weight on Termux.
    Stream copy, no re-encode; raises on any failure so the caller can
    fall back to the full download.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg lipsește din PATH")
    subprocess.run(
        [ffmpeg_bin, "-y", "-v", "error", "-i", url,
         "-map", "0:v:0", "-t", str(seconds), "-c", "copy", "-an",
         "-f", "mp4", part_path],
        check=True, timeout=120, capture_output=True, text=True,
    )
    if not os.path.getsize(part_path):
        raise RuntimeError("segment gol")


def _download_selected_clip(clip, needed_seconds=None):
    """Download a selected clip deterministically into media/ (cached).

    Downloads land in a .part file renamed into place only on success,
    so an interrupted download is never cached as a truncated clip.
    A video far longer than the scene needs (Archive.org classics run
    minutes to hours) is fetched as just its first needed seconds,
    with the full download as fallback.
    """
    if clip.get("local_path") and os.path.exists(clip["local_path"]):
        return clip["local_path"]
    url = clip.get("download_url") or clip.get("preview_url")
    if not url:
        raise ValueError("Clipul selectat nu are URL de descărcare.")
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    if ext not in (".mp4", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".webp"):
        ext = ".mp4" if clip.get("type") == "video" else ".jpg"
    duration = clip.get("duration") or 0
    trim_seconds = None
    if (clip.get("type") == "video" and needed_seconds
            and duration > 60 and duration > needed_seconds * 3):
        trim_seconds = math.ceil(needed_seconds) + 2
    base = f"{clip.get('source', 'clip')}_{clip.get('id', uuid.uuid4().hex)}"
    if trim_seconds:
        filename = f"{base}_first{trim_seconds}s.mp4"
    else:
        filename = f"{base}{ext}"
    os.makedirs(MEDIA_DIR, exist_ok=True)
    local_path = os.path.join(MEDIA_DIR, filename)
    if not (os.path.exists(local_path) and os.path.getsize(local_path)):
        part_path = local_path + ".part"
        try:
            if trim_seconds:
                message_put(
                    f"Descărcare primele {trim_seconds}s din {filename}...")
                try:
                    _fetch_clip_segment(url, trim_seconds, part_path)
                except Exception as err:
                    vlog(f"Segment eșuat pentru {filename} ({err}); "
                         "descărcare integrală")
                    if os.path.exists(part_path):
                        os.remove(part_path)
                    trim_seconds = None
                    filename = f"{base}{ext}"
                    local_path = os.path.join(MEDIA_DIR, filename)
                    part_path = local_path + ".part"
                    if (os.path.exists(local_path)
                            and os.path.getsize(local_path)):
                        clip["local_path"] = local_path
                        return local_path
            if not trim_seconds:
                message_put(f"Descărcare clip {filename}...")
                with requests.get(url, stream=True, timeout=120) as response:
                    response.raise_for_status()
                    with open(part_path, "wb") as f:
                        for chunk in response.iter_content(65536):
                            f.write(chunk)
                if not os.path.getsize(part_path):
                    raise RuntimeError(f"Descărcare goală: {url}")
            os.replace(part_path, local_path)
        except BaseException:
            if os.path.exists(part_path):
                os.remove(part_path)
            raise
        vlog(f"Clip descărcat: {filename} "
             f"({os.path.getsize(local_path) / 1e6:.1f} MB)")
    clip["local_path"] = local_path
    return local_path


@app.route("/api/project/render", methods=["POST"])
def storyboard_render():
    data = request.get_json() or {}
    project = _load_project()
    if not project or not project.get("scenes"):
        return jsonify({"error": "Nu există scene de randat."}), 400
    settings = project.setdefault("settings", {})
    vformat = data.get("format") or settings.get("format", "portrait")
    subtitles_position = str(
        data.get("subtitles_position") or settings.get("subtitles_position", "2")
    )
    settings.update({"format": vformat, "subtitles_position": subtitles_position})

    problems = []
    for scene in project["scenes"]:
        if not scene.get("selected"):
            problems.append(scene["id"])
        elif not scene.get("audio"):
            problems.append(scene["id"])
    if problems:
        return jsonify({
            "error": "Scene fără clip selectat sau fără voce generată.",
            "scenes": problems,
        }), 400

    try:
        scene_clips = []
        for scene in project["scenes"]:
            clips = []
            for clip in scene["selected"]:
                clips.append({
                    "path": _download_selected_clip(
                        clip,
                        needed_seconds=scene["audio"]["duration"]
                        + scene["audio"].get("pause_after", 0),
                    ),
                    "type": clip.get("type", "video"),
                    "duration": clip.get("duration") or 0,
                })
            scene_clips.append({
                # Clip runs through the silence after the scene too.
                "duration": scene["audio"]["duration"]
                + scene["audio"].get("pause_after", 0),
                "clips": clips,
            })
        vlog(f"Randare: {len(scene_clips)} scene, format={vformat}, "
             f"durată totală={sum(s['duration'] for s in scene_clips):.2f}s")
        message_put("Combinare scene...")
        combined_path = combine_scenes(scene_clips, vformat)
        message_put("Generare video final...")
        output_path = generate_video(
            combined_path,
            project.get("audio_path") or os.path.join(FRONTEND_DIR, "ttsoutput.mp3"),
            project.get("subtitles_path"),
            subtitles_position,
        )
    except Exception as e:
        vlog(f"Randare EȘUATĂ: {e}")
        return jsonify({"error": f"Randarea a eșuat: {e}"}), 502

    project["output_path"] = output_path
    _save_project(project)
    message_put("Video generat")
    return jsonify({"ok": True, "output_url": "output.mp4"})


if __name__ == "__main__":
    # Run Flask App
    app.run(debug=True, host=HOST, port=PORT)
