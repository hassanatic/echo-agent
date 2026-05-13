"""
voice.py — voice interface (stub).
Whisper for speech-to-text, pyttsx3 or ElevenLabs for text-to-speech.
Add later once the core agent is working well.
"""


def transcribe_audio(audio_path: str) -> str:
    """Convert audio file to text using Whisper."""
    # TODO: implement with openai-whisper or faster-whisper
    return ""


def speak(text: str):
    """Convert text to speech."""
    # TODO: implement with pyttsx3 (offline) or ElevenLabs (cloud)
    print(f"[TTS stub] {text}")
