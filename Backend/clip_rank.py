"""Optional local CLIP re-ranking for storyboard media candidates.

Uses clip.cpp/ggml through ctypes (stdlib only, no new dependency).
The model and native library live outside the repo (see
scripts/setup_clip.py); when they are missing or fail to load, every
function here degrades to "unavailable" and the caller keeps the
metadata ranking, so the app behaves exactly as before CLIP existed.

Portability: paths are anchored to the project root, library names
are chosen per OS, and an existing benchmark installation
(~/clip.cpp/build + ~/clip-benchmark/*.gguf) is reused when the
project-local models/ directory is not populated yet.
"""

import ctypes
import hashlib
import json
import os
import platform
import threading
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
import time
import urllib.request

from paths import PROJECT_ROOT, TEMP_DIR

MODEL_FILENAME = "CLIP-ViT-B-32-laion2B-s34B-b79K_ggml-model-q8_0.gguf"
TOP_N = 16
METADATA_WEIGHT = 0.01
MAX_THUMB_BYTES = 2 * 1024 * 1024
THUMB_TIMEOUT = 10

_lock = threading.Lock()
_encoder_lock = threading.Lock()
_encoder = None
_encoder_failed = False


def _vlog(message):
    print(f"[clip] {message}", flush=True)


def _lib_names():
    system = platform.system()
    if system == "Windows":
        return "clip.dll", "ggml*.dll"
    if system == "Darwin":
        return "libclip.dylib", "libggml*.dylib"
    return "libclip.so", "libggml*.so"


def _threads(env=None):
    env = os.environ if env is None else env
    try:
        value = int(env.get("CLIP_THREADS") or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        value = min(4, os.cpu_count() or 1)
    return max(1, min(value, 16))


def _enabled(env=None):
    env = os.environ if env is None else env
    return str(env.get("CLIP_ENABLED", "auto")).strip().lower() not in (
        "0", "false", "no", "off",
    )


def find_installation(env=None, root=None, home=None):
    """Locate (lib_dir, model_path) or return (None, None).

    Order: CLIP_LIB_DIR/CLIP_MODEL_PATH, project models/, then an
    existing benchmark install in the home directory.
    """
    env = os.environ if env is None else env
    root = root or PROJECT_ROOT
    home = home or os.path.expanduser("~")
    clip_lib, _ = _lib_names()

    lib_candidates = []
    if env.get("CLIP_LIB_DIR"):
        lib_candidates.append(env["CLIP_LIB_DIR"])
    lib_candidates += [
        os.path.join(root, "models", "clip.cpp", "build"),
        # Multi-config generators (Visual Studio) nest the output.
        os.path.join(root, "models", "clip.cpp", "build", "Release"),
        os.path.join(root, "models", "clip.cpp", "build", "bin"),
        os.path.join(home, "clip.cpp", "build"),
    ]
    model_candidates = []
    if env.get("CLIP_MODEL_PATH"):
        model_candidates.append(env["CLIP_MODEL_PATH"])
    model_candidates += [
        os.path.join(root, "models", "clip", MODEL_FILENAME),
        os.path.join(home, "clip-benchmark", MODEL_FILENAME),
    ]
    lib_dir = next(
        (d for d in lib_candidates if os.path.isfile(os.path.join(d, clip_lib))),
        None,
    )
    model = next((m for m in model_candidates if os.path.isfile(m)), None)
    if lib_dir and model:
        return lib_dir, model
    return None, None


def status(env=None):
    """Cheap availability report; never loads the model."""
    env = os.environ if env is None else env
    lib_dir, model = find_installation(env)
    cache_entries = 0
    try:
        with open(os.path.join(TEMP_DIR, "clip_embeddings.json")) as f:
            cache_entries = len(json.load(f))
    except Exception:
        pass
    return {
        "available": bool(lib_dir and model and _enabled(env)),
        "installed": bool(lib_dir and model),
        "enabled": _enabled(env),
        "model": os.path.basename(model) if model else None,
        "threads": _threads(env),
        "cache_entries": cache_entries,
    }


class _ClipTokens(ctypes.Structure):
    _fields_ = [("data", ctypes.POINTER(ctypes.c_int32)),
                ("size", ctypes.c_size_t)]


class _ClipImageU8(ctypes.Structure):
    _fields_ = [("nx", ctypes.c_int), ("ny", ctypes.c_int),
                ("data", ctypes.POINTER(ctypes.c_uint8))]


class _ClipImageF32(ctypes.Structure):
    _fields_ = [("nx", ctypes.c_int), ("ny", ctypes.c_int),
                ("data", ctypes.POINTER(ctypes.c_float))]


class _ClipTextHparams(ctypes.Structure):
    _fields_ = [("n_vocab", ctypes.c_int32), ("num_positions", ctypes.c_int32),
                ("hidden_size", ctypes.c_int32),
                ("n_intermediate", ctypes.c_int32),
                ("projection_dim", ctypes.c_int32), ("n_head", ctypes.c_int32),
                ("n_layer", ctypes.c_int32), ("eps", ctypes.c_float)]


class ClipEncoder:
    """Thin ctypes wrapper around clip.cpp; vectors come back normalized."""

    def __init__(self, lib_dir, model_path, threads):
        self.model_name = os.path.basename(model_path)
        self.threads = threads
        clip_lib, ggml_pattern = _lib_names()
        if platform.system() == "Windows" and hasattr(os, "add_dll_directory"):
            os.add_dll_directory(lib_dir)
        import glob
        # ggml first (libclip depends on it), base library before the rest.
        ggml_files = sorted(
            glob.glob(os.path.join(lib_dir, ggml_pattern)),
            key=lambda f: ("base" not in os.path.basename(f), f),
        )
        self._ggml = [ctypes.CDLL(f) for f in ggml_files]
        lib = ctypes.CDLL(os.path.join(lib_dir, clip_lib))
        lib.clip_model_load.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.clip_model_load.restype = ctypes.c_void_p
        lib.clip_get_text_hparams.argtypes = [ctypes.c_void_p]
        lib.clip_get_text_hparams.restype = ctypes.POINTER(_ClipTextHparams)
        lib.clip_tokenize.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                      ctypes.POINTER(_ClipTokens)]
        lib.clip_tokenize.restype = ctypes.c_bool
        lib.clip_text_encode.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_ClipTokens),
            ctypes.POINTER(ctypes.c_float), ctypes.c_bool]
        lib.clip_text_encode.restype = ctypes.c_bool
        lib.clip_image_u8_make.restype = ctypes.POINTER(_ClipImageU8)
        lib.clip_image_f32_make.restype = ctypes.POINTER(_ClipImageF32)
        lib.clip_image_load_from_file.argtypes = [
            ctypes.c_char_p, ctypes.POINTER(_ClipImageU8)]
        lib.clip_image_load_from_file.restype = ctypes.c_bool
        lib.clip_image_preprocess.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_ClipImageU8),
            ctypes.POINTER(_ClipImageF32)]
        lib.clip_image_preprocess.restype = ctypes.c_bool
        lib.clip_image_encode.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_ClipImageF32),
            ctypes.POINTER(ctypes.c_float), ctypes.c_bool]
        lib.clip_image_encode.restype = ctypes.c_bool
        lib.clip_image_u8_free.argtypes = [ctypes.POINTER(_ClipImageU8)]
        lib.clip_image_f32_free.argtypes = [ctypes.POINTER(_ClipImageF32)]
        lib.clip_free.argtypes = [ctypes.c_void_p]
        self.lib = lib
        started = time.perf_counter()
        self.ctx = lib.clip_model_load(model_path.encode(), 0)
        if not self.ctx:
            raise RuntimeError(f"nu am putut încărca modelul {model_path}")
        self.dim = lib.clip_get_text_hparams(self.ctx).contents.projection_dim
        _vlog(f"model încărcat: {self.model_name} "
              f"({time.perf_counter() - started:.2f}s, {threads} thread-uri)")
        self._warmup_tokenizer()

    def _warmup_tokenizer(self):
        # clip.cpp prints "clip_tokenize: unknown token ' '" to stderr
        # on the very first tokenize call only; scoring is unaffected
        # (benchmark ranking was 9/10 with it). Burn that first call
        # here with stderr muted so the terminal stays clean.
        try:
            saved = os.dup(2)
            devnull = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(devnull, 2)
                tokens = _ClipTokens()
                self.lib.clip_tokenize(self.ctx, b"warmup",
                                       ctypes.byref(tokens))
            finally:
                os.dup2(saved, 2)
                os.close(devnull)
                os.close(saved)
        except Exception:
            pass

    def encode_text(self, text):
        tokens = _ClipTokens()
        if not self.lib.clip_tokenize(
                self.ctx, text.encode(), ctypes.byref(tokens)):
            raise RuntimeError("tokenizare CLIP eșuată")
        vec = (ctypes.c_float * self.dim)()
        if not self.lib.clip_text_encode(
                self.ctx, self.threads, ctypes.byref(tokens), vec, True):
            raise RuntimeError("encode text CLIP eșuat")
        return list(vec)

    def encode_image(self, path):
        img = self.lib.clip_image_u8_make()
        proc = self.lib.clip_image_f32_make()
        try:
            if not self.lib.clip_image_load_from_file(path.encode(), img):
                raise RuntimeError(f"imagine ilizibilă: {path}")
            if not self.lib.clip_image_preprocess(self.ctx, img, proc):
                raise RuntimeError("preprocess CLIP eșuat")
            vec = (ctypes.c_float * self.dim)()
            if not self.lib.clip_image_encode(
                    self.ctx, self.threads, proc, vec, True):
                raise RuntimeError("encode imagine CLIP eșuat")
            return list(vec)
        finally:
            self.lib.clip_image_u8_free(img)
            self.lib.clip_image_f32_free(proc)


def _get_encoder():
    """Lazy singleton; a load failure disables CLIP for the session."""
    global _encoder, _encoder_failed
    if _encoder is not None or _encoder_failed:
        return _encoder
    with _encoder_lock:
        # Parallel scene searches race here on first use; without the
        # lock each loaded its own copy of the model.
        if _encoder is not None or _encoder_failed:
            return _encoder
        if not _enabled():
            return None
        lib_dir, model = find_installation()
        if not lib_dir:
            return None
        try:
            _encoder = ClipEncoder(lib_dir, model, _threads())
        except Exception as e:
            _encoder_failed = True
            _vlog(f"indisponibil, continui pe metadata: {e}")
            return None
    return _encoder


def _fetch_thumb_bytes(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "MoneyPrinter-Enhanced/clip-rank"})
    with urllib.request.urlopen(request, timeout=THUMB_TIMEOUT) as response:
        data = response.read(MAX_THUMB_BYTES + 1)
    if len(data) > MAX_THUMB_BYTES:
        raise ValueError("thumbnail prea mare")
    if not (data[:3] == b"\xff\xd8\xff"
            or data[:8] == b"\x89PNG\r\n\x1a\n"
            or data[:4] == b"RIFF"):
        raise ValueError("thumbnail nu e imagine")
    return data


def _thumb_path(url, fetch_bytes, thumb_dir, cache_key=None):
    digest = hashlib.sha256((cache_key or url).encode()).hexdigest()
    path = os.path.join(thumb_dir, digest + ".img")
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return path
    data = fetch_bytes(url)
    os.makedirs(thumb_dir, exist_ok=True)
    # Unique .part name: parallel searches may fetch the same thumb.
    part = f"{path}.{uuid.uuid4().hex}.part"
    try:
        with open(part, "wb") as f:
            f.write(data)
        os.replace(part, path)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise
    return path


def _load_embedding_cache(cache_path):
    try:
        with open(cache_path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_embedding_cache(cache_path, cache):
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    part = cache_path + ".part"
    with open(part, "w") as f:
        json.dump(cache, f)
    os.replace(part, cache_path)


def _sanitize_visual(visual):
    """CLIP's BPE tokenizer prints "unknown token" for characters
    outside its vocab (diacritics, fancy punctuation, double spaces).
    Fold to plain ASCII words; the visual meaning survives."""
    folded = unicodedata.normalize("NFKD", visual or "")
    ascii_text = folded.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_text.split())


def _small_thumb_url(candidate):
    """Ask the provider CDN for a small thumbnail when it supports it:
    CLIP resizes to 224px anyway, and full-size thumbs dominate the
    download+decode time on the phone."""
    url = candidate.get("thumb") or ""
    if "images.pexels.com" in url and "w=" not in url:
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}auto=compress&w=320"
    if "pixabay.com" in url:
        return url.replace("_640.", "_340.").replace("_1280.", "_340.")
    return url


def rerank(candidates, visual, encoder=None, fetch_bytes=None,
           thumb_dir=None, cache_path=None, top_n=TOP_N):
    """Re-order the top metadata candidates by visual similarity.

    Returns a new list of shallow copies (the media cache objects are
    never mutated). Candidates that cannot be scored keep their
    metadata order after the scored ones. Any CLIP failure returns the
    candidates unchanged.
    """
    visual = _sanitize_visual(visual)
    if not visual or not candidates:
        return candidates
    encoder = encoder if encoder is not None else _get_encoder()
    if encoder is None:
        return candidates
    fetch_bytes = fetch_bytes or _fetch_thumb_bytes
    thumb_dir = thumb_dir or os.path.join(TEMP_DIR, "clip_thumbs")
    cache_path = cache_path or os.path.join(TEMP_DIR, "clip_embeddings.json")

    started = time.perf_counter()
    head = [dict(c) for c in candidates[:top_n]]
    # Download thumbnails in parallel first (network-bound); only the
    # encode step needs the serialized ggml context. Doing downloads
    # inside the lock made parallel scene searches queue behind each
    # other's network waits.
    known_cache = _load_embedding_cache(cache_path)

    def prepare(item):
        thumb = item.get("thumb") or ""
        if not thumb:
            return item, None, None
        key = hashlib.sha256(
            (encoder.model_name + "|" + thumb).encode()).hexdigest()
        if key in known_cache:
            return item, key, ""  # embedding cached, no download needed
        try:
            path = _thumb_path(_small_thumb_url(item), fetch_bytes, thumb_dir,
                               cache_key=thumb)
        except Exception as e:
            _vlog(f"candidat nescorat ({item.get('source')} "
                  f"{item.get('id')}): {e}")
            return item, key, None
        return item, key, path

    with ThreadPoolExecutor(max_workers=4) as pool:
        prepared = list(pool.map(prepare, head))
    download_s = time.perf_counter() - started
    encode_started = time.perf_counter()
    with _lock:
        try:
            text_vec = encoder.encode_text(visual)
        except Exception as e:
            _vlog(f"encode text eșuat, continui pe metadata: {e}")
            return candidates
        cache = _load_embedding_cache(cache_path)
        cache_dirty = False
        scored, unscored = [], []
        cached_count = 0
        for item, key, path in prepared:
            if key is None or path is None:
                unscored.append(item)
                continue
            if path == "" and key not in cache:
                unscored.append(item)
                continue
            vec = cache.get(key)
            if vec:
                cached_count += 1
            else:
                try:
                    vec = encoder.encode_image(path)
                except Exception as e:
                    _vlog(f"candidat nescorat ({item.get('source')} "
                          f"{item.get('id')}): {e}")
                    unscored.append(item)
                    continue
                cache[key] = [round(v, 5) for v in vec]
                cache_dirty = True
            if len(vec) != len(text_vec):
                unscored.append(item)
                continue
            item["clip_score"] = round(
                sum(a * b for a, b in zip(text_vec, vec)), 4)
            scored.append(item)
        if cache_dirty:
            try:
                _save_embedding_cache(cache_path, cache)
            except Exception as e:
                _vlog(f"cache embeddings nesalvat: {e}")
    encode_s = time.perf_counter() - encode_started
    rest = [dict(c) for c in candidates[top_n:]]
    scored.sort(
        key=lambda c: -(c["clip_score"]
                        + METADATA_WEIGHT * (c.get("score") or 0)))
    if scored:
        top = scored[0]
        _vlog(f"{len(scored)}/{min(top_n, len(candidates))} candidați "
              f"scorați ({cached_count} din cache) în "
              f"{time.perf_counter() - started:.1f}s "
              f"(descărcare {download_s:.1f}s, encode {encode_s:.1f}s); "
              f"top: {top.get('source')} {top.get('type')} "
              f"CLIP {top['clip_score']} metadata {top.get('score')}")
    return scored + unscored + rest
