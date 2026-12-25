"""Coqui XTTS-v2 read by this process (the "coqui_xtts" voice provider): the narration is spoken
in a voice cloned from a sample file in data/xtts/voices, in any of the model's 17 languages.
The model (XTTS-v2, about 1.8 GB from Hugging Face on first use) loads once and stays resident
while the app runs, so testing voices and settings doesn't pay the load cost again — no Docker.
Each line becomes mono samples at tts.SAMPLE_RATE, like the other voices."""
import os
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from . import video
from .online_voices import Problem, _resample
from .store import DATA_ROOT
from .tts import SAMPLE_RATE

MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"
LANGUAGES = {"en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl",
             "cs", "ar", "zh-cn", "ja", "hu", "ko", "hi"}

VOICES_DIR = DATA_ROOT / "xtts" / "voices"  # the voice samples it clones (wav/mp3/flac/ogg)

TEMPO = 1.0        # the recap pace: an ffmpeg atempo pass speeds the audio up by this much
VOICE_SPEED = 0.95  # XTTS's own speed knob (0.8-1.2); just under 1.0 reads more deliberately
# the sampling knobs the listening tests settled on: a high repetition penalty suppresses
# legitimate repeated sounds (Hindi matras) and garbles the syllables, a high temperature
# makes the reading wander; 0.6 keeps it accurate and natural
SAMPLING = {"temperature": 0.6, "top_p": 0.85, "top_k": 50,
            "repetition_penalty": 2.0, "length_penalty": 1.0}
# alternates to audition: python -m recap.xtts [text] writes each into data/xtts/output
VARIANTS = {  # name -> (sampling, voice speed, tempo)
    "natural": (SAMPLING, 0.95, 1.0),
    "steady": ({"temperature": 0.5, "top_p": 0.8, "top_k": 40,
                "repetition_penalty": 2.0, "length_penalty": 1.0}, 0.9, 1.0),
    "lively": ({"temperature": 0.8, "top_p": 0.9, "top_k": 50,
                "repetition_penalty": 2.0, "length_penalty": 1.0}, 1.0, 1.0),
    "old": ({"temperature": 0.75, "top_p": 0.9, "top_k": 50,
             "repetition_penalty": 2.0, "length_penalty": 1.0}, 1.1, 1.3),
}

_engine = None            # (the XTTS model, its sample rate); loads on first use, then stays
_lock = threading.Lock()  # the model loads, conditions and voices one line at a time
_conditioning = {}        # the voice file's speaker latents (recomputed when the file changes)


def installed() -> bool:
    """The coqui-tts package can be imported (the model itself downloads on first use)."""
    try:
        import TTS  # noqa: F401
        return True
    except ImportError:
        return False


def voices() -> list[str]:
    """The voice samples in data/xtts/voices, the names the Voice settings list."""
    if not VOICES_DIR.is_dir():
        return []
    return sorted(p.name for p in VOICES_DIR.iterdir()
                  if p.suffix.lower() in (".wav", ".mp3", ".flac", ".ogg"))


def _get():
    global _engine
    if _engine is None:
        if not installed():
            raise Problem("bad", "The coqui-tts package isn't installed in the app's environment "
                                 "(pip install coqui-tts \"spacy[ja]\").")
        os.environ.setdefault("COQUI_TOS_AGREED", "1")  # the model's download asks for it
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # Windows caches without links
        import torch
        from TTS.api import TTS
        torch.set_num_threads(int(os.getenv("OMP_NUM_THREADS", "6")))
        torch.set_num_interop_threads(1)
        tts = TTS(model_name=MODEL_NAME, progress_bar=False).to("cpu")
        _engine = (tts.synthesizer.tts_model, tts.synthesizer.output_sample_rate)
    return _engine


def _speaker(model, voice: str):
    """The voice file's conditioning latents, cached until the file changes."""
    name = Path(voice or "voice-sample-clean.wav").name
    path = VOICES_DIR / name
    if not path.is_file():
        raise Problem("voice", f"No voice sample named {name}: put the wav/mp3 to clone "
                               f"in {VOICES_DIR}.")
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _conditioning.get(name)
    if cached is None or cached[0] != key:
        _conditioning.clear()
        _conditioning[name] = (key, model.get_conditioning_latents(
            audio_path=[str(path)], gpt_cond_len=12, gpt_cond_chunk_len=4,
            max_ref_length=10, sound_norm_refs=True))
    return _conditioning[name][1]


def _tempo(audio: np.ndarray, factor: float) -> np.ndarray:
    """ffmpeg's atempo pass, which shortens the take without touching the pitch."""
    if abs(factor - 1.0) < 1e-3 or not len(audio):
        return audio
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        return audio
    filters, remaining = [], factor
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining}")
    with tempfile.TemporaryDirectory(prefix="xtts-") as d:
        src, dst = Path(d) / "in.wav", Path(d) / "out.wav"
        sf.write(src, audio, SAMPLE_RATE, subtype="PCM_16")
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(src),
                        "-filter:a", ",".join(filters), str(dst)], check=True)
        out, _ = sf.read(dst, dtype="float32")
    return out


def _render(text: str, voice: str, language: str, sampling: dict, voice_speed: float) -> np.ndarray:
    with _lock:  # one line at a time: the model isn't built for parallel calls
        model, rate = _get()
        gpt_cond_latent, speaker_embedding = _speaker(model, voice)
        try:
            result = model.inference(text.strip(), language, gpt_cond_latent, speaker_embedding,
                                     **sampling, speed=voice_speed, do_sample=True,
                                     enable_text_splitting=True)
        except Problem:
            raise
        except Exception as e:
            raise Problem("bad", f"XTTS failed to read the line: {e}") from e
    audio = np.asarray(result["wav"], dtype=np.float32).flatten()
    if not audio.size:
        raise Problem("bad", "XTTS returned empty audio")
    return _resample(audio, rate)


def speak(text: str, voice: str, speed: float, language: str) -> np.ndarray:
    """One narration line in the cloned voice; mono float32 at tts.SAMPLE_RATE."""
    language = (language or "en").lower()
    if language not in LANGUAGES:
        raise Problem("bad", f"XTTS doesn't read '{language}' (its languages: "
                             f"{', '.join(sorted(LANGUAGES))}).")
    return _tempo(_render(text, voice, language, SAMPLING, VOICE_SPEED), TEMPO * float(speed))


if __name__ == "__main__":
    # .venv/Scripts/python -m recap.xtts [text]: reads the text (or a stock line) with the
    # Settings voice and language in each VARIANTS setting, writing data/xtts/output/xtts-<name>.wav
    import sys

    from .store import global_settings

    s = global_settings()
    voice, language = s.get("coqui_voice"), (s.get("coqui_language") or "en").lower()
    text = " ".join(sys.argv[1:]).strip() or (
        "खून की नदियाँ बह रही थीं, और जिस गुरु पर उसने अपनी जान से ज़्यादा भरोसा किया, उसी ने उसकी छाती में खंजर घोंप दिया!"
        if language == "hi" else
        "The rivers ran red with blood, and the guru he trusted more than his own life drove a dagger into his chest.")
    out = VOICES_DIR.parent / "output"
    out.mkdir(parents=True, exist_ok=True)
    for name, (sampling, voice_speed, tempo) in VARIANTS.items():
        audio = _tempo(_render(text, voice, language, sampling, voice_speed), tempo)
        path = out / f"xtts-{name}.wav"
        sf.write(str(path), audio, SAMPLE_RATE, subtype="PCM_16")
        print(f"{path} ({len(audio) / SAMPLE_RATE:.1f} s)")
