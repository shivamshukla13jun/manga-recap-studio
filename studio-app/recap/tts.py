"""Text-to-speech: one narration line with the voice chosen in Settings → Voice. The providers
live in online_voices.py (Microsoft Edge's, ElevenLabs) and chatterbox.py; each returns
mono float32 samples at SAMPLE_RATE."""
import numpy as np

SAMPLE_RATE = 24000

PROVIDER_IDS = ("chatterbox", "edge", "elevenlabs")


def provider_of(settings: dict) -> str:
    """The voice provider these settings name; anything else (a value saved before a provider was
    removed, Coqui XTTS's "coqui_xtts" among them) falls back to the default, Chatterbox."""
    p = settings.get("voice_provider")
    return p if p in PROVIDER_IDS else "chatterbox"


def speak(text: str, settings: dict) -> np.ndarray:
    """One narration line with the voice chosen in Settings → Voice."""
    provider = provider_of(settings)
    if provider == "edge":
        from . import online_voices
        return online_voices.edge_speak(text, settings.get("edge_voice"), settings.get("speed", 1.0))
    if provider == "elevenlabs":
        from . import online_voices
        return online_voices.eleven_speak(text, settings.get("elevenlabs_voice"), settings.get("elevenlabs_model"),
                                          settings.get("speed", 1.0))
    from . import chatterbox  # Chatterbox in this process: cloned or built-in voice (the default)
    return chatterbox.speak(text, settings.get("chatterbox_voice"), settings.get("speed", 1.0),
                            settings.get("chatterbox_language", "en"))
