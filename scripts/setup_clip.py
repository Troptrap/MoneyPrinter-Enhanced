#!/usr/bin/env python3
"""Install the optional local CLIP model + clip.cpp library.

Cross-platform (Termux, Linux, macOS, Windows), stdlib only,
idempotent: re-running skips whatever is already in place.

Prerequisites (compiler, CMake, Git):
  Termux:        pkg install git cmake clang
  Debian/Ubuntu: sudo apt install git cmake build-essential
  macOS:         xcode-select --install && brew install cmake git
  Windows:       Visual Studio Build Tools (C++), CMake, Git

Usage:
  python scripts/setup_clip.py [--jobs N] [--skip-build] [--skip-model]

Result, relative to the project root (gitignored):
  models/clip.cpp/build/libclip.*   (native library)
  models/clip/<model>.gguf          (157 MB, LAION ViT-B/32 q8_0)

Without this install the app works exactly as before; CLIP only
re-ranks storyboard media candidates by visual similarity.
"""

import argparse
import os
import platform
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(PROJECT_ROOT, "models")
CLIP_CPP_DIR = os.path.join(MODELS_DIR, "clip.cpp")
MODEL_DIR = os.path.join(MODELS_DIR, "clip")
MODEL_FILENAME = "CLIP-ViT-B-32-laion2B-s34B-b79K_ggml-model-q8_0.gguf"
MODEL_URL = ("https://huggingface.co/mys/ggml_CLIP-ViT-B-32-laion2B-s34B-b79K"
             "/resolve/main/" + MODEL_FILENAME)
CLIP_CPP_URL = "https://github.com/monatis/clip.cpp.git"


def lib_filename():
    system = platform.system()
    if system == "Windows":
        return "clip.dll"
    if system == "Darwin":
        return "libclip.dylib"
    return "libclip.so"


def run(command):
    print("+", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def require(tool):
    if shutil.which(tool) is None:
        sys.exit(f"Lipsește {tool}. Vezi prerechizitele din docstring-ul "
                 f"scriptului pentru sistemul tău.")


def build(jobs):
    lib_path = os.path.join(CLIP_CPP_DIR, "build", lib_filename())
    if os.path.isfile(lib_path):
        print(f"Biblioteca există deja: {lib_path}")
        return
    require("git")
    require("cmake")
    os.makedirs(MODELS_DIR, exist_ok=True)
    if not os.path.isdir(os.path.join(CLIP_CPP_DIR, ".git")):
        run(["git", "clone", "--recurse-submodules",
             CLIP_CPP_URL, CLIP_CPP_DIR])
    # CMAKE_POLICY_VERSION_MINIMUM: clip.cpp's ggml declares a CMake
    # minimum that current CMake (Termux) no longer accepts; the flag
    # is harmless on older CMake versions.
    run(["cmake", "-S", CLIP_CPP_DIR, "-B",
         os.path.join(CLIP_CPP_DIR, "build"),
         "-DCMAKE_BUILD_TYPE=Release",
         "-DBUILD_SHARED_LIBS=ON",
         "-DCLIP_NATIVE=ON",
         "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"])
    run(["cmake", "--build", os.path.join(CLIP_CPP_DIR, "build"),
         "--config", "Release", "-j", str(jobs)])
    if not os.path.isfile(lib_path):
        # Multi-config generators (Visual Studio) nest the output.
        for candidate in (
                os.path.join(CLIP_CPP_DIR, "build", "Release", lib_filename()),
                os.path.join(CLIP_CPP_DIR, "build", "bin", lib_filename())):
            if os.path.isfile(candidate):
                print(f"Notă: biblioteca e în {candidate}; setează "
                      f"CLIP_LIB_DIR={os.path.dirname(candidate)} în .env")
                return
        sys.exit(f"Build terminat dar {lib_path} lipsește.")


def download_model():
    dest = os.path.join(MODEL_DIR, MODEL_FILENAME)
    os.makedirs(MODEL_DIR, exist_ok=True)
    existing = os.path.getsize(dest) if os.path.isfile(dest) else 0
    request = urllib.request.Request(
        MODEL_URL, headers={"User-Agent": "MoneyPrinter-Enhanced/setup-clip"})
    if existing:
        request.add_header("Range", f"bytes={existing}-")
    try:
        response = urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as e:
        if existing and e.code == 416:
            print(f"Modelul e complet: {dest} ({existing / 1e6:.0f} MB)")
            return
        raise
    except Exception as e:
        if existing:
            print(f"Modelul există deja ({existing / 1e6:.0f} MB), "
                  f"verificarea a eșuat ({e}); îl păstrez.")
            return
        raise
    with response:
        if existing and response.status == 416:
            print(f"Modelul e complet: {dest} ({existing / 1e6:.0f} MB)")
            return
        append = existing and response.status == 206
        mode = "ab" if append else "wb"
        done = existing if append else 0
        total = done + int(response.headers.get("Content-Length") or 0)
        print(f"Descarc modelul ({total / 1e6:.0f} MB) în {dest} ...")
        with open(dest, mode) as f:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r  {done / 1e6:.0f}/{total / 1e6:.0f} MB",
                          end="", flush=True)
        print()
    size = os.path.getsize(dest)
    if total and size != total:
        sys.exit(f"Descărcare incompletă: {size} din {total} bytes. "
                 f"Rulează din nou scriptul, continuă de unde a rămas.")
    print(f"Model gata: {dest} ({size / 1e6:.0f} MB)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1),
                        help="joburi paralele de compilare (implicit max 4)")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--skip-model", action="store_true")
    args = parser.parse_args()
    if not args.skip_build:
        build(max(1, args.jobs))
    if not args.skip_model:
        download_model()
    print("Gata. CLIP se activează automat la prima căutare media din "
          "storyboard; dezactivare cu CLIP_ENABLED=0 în .env.")


if __name__ == "__main__":
    main()
