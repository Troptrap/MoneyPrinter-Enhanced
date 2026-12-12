"""Gemini Live API engine: text generation and TTS.

Adapted from the user's gemini_tts_mod.py (separate project), based on the
official Gemini Live API documentation (google-genai SDK).

Differences from the original module, for integration into this project:
- The client is created lazily, so importing this module never fails when
  no API key is configured.
- The API key is read from GEMINI_API_KEY or GOOGLE_API_KEY (the project
  historically uses GOOGLE_API_KEY in .env).
- .env is loaded from the project root via paths.ENV_PATH, not the cwd.
- Synchronous wrappers (tts_sync / generate_text_sync) are provided for
  the Flask backend; they raise instead of returning False/"" on failure.

Note: generate_text returns the transcription of the spoken reply. For
structured output (JSON scenes/keywords) prefer the classic
generate_content path in gpt.py (ai_model="gemmini").
"""

import asyncio
import os
import wave
import warnings
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from paths import ENV_PATH

warnings.filterwarnings("ignore", category=DeprecationWarning)

load_dotenv(ENV_PATH)

MODEL = os.getenv("GEMINI_LIVE_MODEL", "models/gemini-3.1-flash-live-preview")
SAMPLE_RATE = 24000  # Standard rate for Gemini Live (24kHz)

VOICES = [
    "Aoede",
    "Charon",
    "Fenrir",
    "Kore",
    "Puck",
    "Orbit",
    "Zephyr",
    "Leda",
    "Orus",
    "Schedar",
]
DEFAULT_VOICE = "Zephyr"

TTS_SYSTEM_PROMPT = (
    "You are a text-to-speech engine. "
    "Read the user's message EXACTLY as written. "
    "Do NOT add greetings, commentary, or any words of your own."
)

_client = None


def _get_client():
    """Create the Gemini client on first use; raise clearly without a key."""
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get(
            "GOOGLE_API_KEY"
        )
        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY / GOOGLE_API_KEY lipsește din .env — "
                "motorul Gemini Live nu poate fi folosit."
            )
        _client = genai.Client(
            http_options={"api_version": "v1beta"},
            api_key=api_key,
        )
    return _client


def _speech_config(voice):
    return types.SpeechConfig(
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
        )
    )


def _voice_or_default(voice):
    return voice if voice in VOICES else DEFAULT_VOICE


async def tts(text: str, output: str = "output.wav", voice: str = DEFAULT_VOICE) -> bool:
    """Synthesize text to a WAV file (mono, 16-bit, 24kHz) via Live API."""
    voice = _voice_or_default(voice)
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=TTS_SYSTEM_PROMPT)]),
        speech_config=_speech_config(voice),
    )

    audio_chunks = []
    try:
        async with _get_client().aio.live.connect(model=MODEL, config=config) as session:
            await session.send_realtime_input(text=text)
            async for response in session.receive():
                if response.server_content and response.server_content.model_turn:
                    for part in response.server_content.model_turn.parts:
                        if part.inline_data:
                            audio_chunks.append(part.inline_data.data)
    except Exception as e:
        print(f"[-] Eroare în timpul sesiunii Live TTS: {e}")
        return False

    if not audio_chunks:
        print("[-] Nu s-au primit date audio de la server.")
        return False

    pcm_data = b"".join(audio_chunks)
    out_file = Path(output)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_file), "wb") as wf:
        wf.setnchannels(1)  # Mono
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm_data)
    return True


async def generate_text(prompt: str, voice: str = DEFAULT_VOICE) -> str:
    """Generate text via Live API; returns the output transcription."""
    voice = _voice_or_default(voice)
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=_speech_config(voice),
    )

    text_pieces = []
    async with _get_client().aio.live.connect(model=MODEL, config=config) as session:
        await session.send_realtime_input(text=prompt)
        async for response in session.receive():
            content = response.server_content
            if content and content.output_transcription:
                text_pieces.append(content.output_transcription.text)
    return "".join(text_pieces).strip()


def tts_sync(text: str, output: str, voice: str = DEFAULT_VOICE) -> str:
    """Blocking TTS for the Flask backend. Raises on failure."""
    if not asyncio.run(tts(text=text, output=output, voice=voice)):
        raise RuntimeError("Gemini Live TTS a eșuat (vezi logul de mai sus).")
    return output


def generate_text_sync(prompt: str, voice: str = DEFAULT_VOICE) -> str:
    """Blocking text generation for the Flask backend. Raises on failure."""
    response = asyncio.run(generate_text(prompt=prompt, voice=voice))
    if not response:
        raise RuntimeError("Gemini Live nu a întors niciun text.")
    return response
