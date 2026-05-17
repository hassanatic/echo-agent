"""
voice.py — voice interface for Echo.

TTS priority:  ElevenLabs (if key + voice cloned) → edge-tts (free, natural) → macOS say
STT:           OpenAI Whisper (local, free)

Voices for edge-tts (natural, free):
  Male British:   en-GB-RyanNeural
  Male US:        en-US-GuyNeural
  Male Irish:     en-IE-ConnorNeural
  Female British: en-GB-SoniaNeural
  Female US:      en-US-JennyNeural

Set ECHO_VOICE in .env to pick your preferred voice.
"""

import os
import subprocess
import tempfile
import asyncio
import re


def speak(text: str):
    """Speak text. Tries ElevenLabs → edge-tts → macOS say."""
    text = re.sub(r'[*#`_]', '', text).strip()
    if not text:
        return

    el_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if el_key and _speak_elevenlabs(text, el_key):
        return
    if _speak_edge(text):
        return
    _speak_macos(text)


def _speak_edge(text: str) -> bool:
    """Microsoft edge-tts — free, natural neural voices."""
    try:
        import edge_tts
        voice = os.getenv("ECHO_VOICE", "en-GB-RyanNeural")

        async def _run():
            tts = edge_tts.Communicate(text, voice=voice)
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                path = f.name
            await tts.save(path)
            return path

        path = asyncio.run(_run())
        subprocess.run(["afplay", path], check=False)
        os.unlink(path)
        return True
    except Exception as e:
        print(f"edge-tts error: {e}")
        return False


def _speak_macos(text: str):
    voice = os.getenv("MACOS_VOICE", "Daniel")
    subprocess.run(["say", "-v", voice, text], check=False)


def _speak_elevenlabs(text: str, api_key: str) -> bool:
    """ElevenLabs — best quality, needs a cloned voice on free tier."""
    try:
        import requests
        voices = requests.get(
            "https://api.elevenlabs.io/v1/voices",
            headers={"xi-api-key": api_key}, timeout=8
        ).json().get("voices", [])
        if not voices:
            return False

        voice_id = os.getenv("ELEVENLABS_VOICE_ID") or voices[0]["voice_id"]
        resp = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            headers={"xi-api-key": api_key, "Content-Type": "application/json"},
            json={"text": text, "model_id": "eleven_turbo_v2",
                  "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}},
            timeout=15
        )
        if resp.status_code != 200:
            return False
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(resp.content)
            path = f.name
        subprocess.run(["afplay", path], check=False)
        os.unlink(path)
        return True
    except Exception:
        return False


def transcribe_file(audio_path: str) -> str:
    try:
        import whisper
        model = whisper.load_model(os.getenv("WHISPER_MODEL", "base"))
        return model.transcribe(audio_path)["text"].strip()
    except Exception as e:
        return f"Transcription error: {e}"


def transcribe_telegram_voice(file_bytes: bytes, file_ext: str = ".ogg") -> str:
    with tempfile.NamedTemporaryFile(suffix=file_ext, delete=False) as f:
        f.write(file_bytes)
        path = f.name
    try:
        return transcribe_file(path)
    finally:
        try:
            os.unlink(path)
        except Exception:
            pass


def run_voice_loop():
    try:
        import sounddevice as sd
        import numpy as np
        import scipy.io.wavfile as wav
    except ImportError:
        subprocess.run(["pip", "install", "sounddevice", "scipy", "--quiet"], check=False)
        import sounddevice as sd
        import numpy as np
        import scipy.io.wavfile as wav

    from core.agent import EchoAgent
    from dotenv import load_dotenv
    load_dotenv()

    agent = EchoAgent()
    rate  = 16000
    voice = os.getenv("ECHO_VOICE", "en-GB-RyanNeural")

    print(f"\nEcho voice mode — {voice}")
    print("Press Enter to speak, Enter again to stop. Ctrl+C to quit.\n")
    speak("Hey, I'm ready. Talk to me.")

    while True:
        try:
            input("[ Enter to speak ]")
        except KeyboardInterrupt:
            print("\nBye.")
            break

        print("Listening...")
        frames    = []
        recording = [True]

        def cb(indata, f, t, status):
            if recording[0]:
                frames.append(indata.copy())

        stream = sd.InputStream(samplerate=rate, channels=1, callback=cb)
        stream.start()
        try:
            input()
        except KeyboardInterrupt:
            pass
        recording[0] = False
        stream.stop()
        stream.close()

        if not frames:
            continue

        audio = np.concatenate(frames, axis=0)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            wav.write(f.name, rate, audio)
            tmp = f.name

        print("Thinking...")
        text = transcribe_file(tmp)
        os.unlink(tmp)

        if not text or "error" in text.lower():
            print("Didn't catch that.")
            continue

        print(f"You: {text}")
        response = agent.chat(text)
        print(f"Echo: {response}\n")
        speak(response)
