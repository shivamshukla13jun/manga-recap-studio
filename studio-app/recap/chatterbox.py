"""Chatterbox (Resemble AI) read by this process (the "chatterbox" voice provider): a newer,
more natural reader than XTTS — it clones a voice from a sample file kept with XTTS's in
data/xtts/voices, or reads with its built-in voice when "(built-in voice)" is chosen. The
model (about 3.2 GB) is read from data/chatterbox when the files are there, else downloaded
from Hugging Face on first use; it loads once and stays resident while the app runs. Its
pinned packages fight the app's, so it's installed by hand, not by requirements.txt. Each
line becomes mono samples at tts.SAMPLE_RATE, like tts.synthesize."""
import os
import threading
from pathlib import Path

import numpy as np

from . import addon
from .online_voices import Problem, _resample
from .store import DATA_ROOT
from .tts import SAMPLE_RATE
from .xtts import VOICES_DIR, _tempo

BUILTIN = "(built-in voice)"  # the model's own voice, no cloning — voices() lists it first
MODEL_DIR = DATA_ROOT / "chatterbox"
MODEL_FILES = ("ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt",
               "grapheme_mtl_merged_expanded_v1.json", "conds.pt", "Cangjie5_TC.json")
# The package's tokenizer fetches Cangjie5_TC.json itself into MODEL_DIR/models--ResembleAI--chatterbox
# (a small HF cache subtree): it belongs there — deleting it triggers a re-download at first use.
# The model is fetched from setup (or the app) when it's missing: Resemble AI's multilingual
# Chatterbox, checked against each file's size and SHA-256, its revision pinned.
DOWNLOAD = addon.Download(MODEL_DIR, {
    "ve.pt": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18", "ve.pt",
              5698626, "4b16d836bc598509860f6fa068165a8bb5e9ac84f05582dfcf278a5a372879f1"),
    "t3_mtl23ls_v2.safetensors": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
              "t3_mtl23ls_v2.safetensors", 2143989752,
              "b1237586127ce98e7800a68e49938eb5092846862aabcb6e17b2fda7889a6c75"),
    "s3gen.pt": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18", "s3gen.pt",
              1057165844, "9b9ff07e60b20c136e2b1b3d7563a24604e8d2c4c267888d1ee929dd0151d2a3"),
    "grapheme_mtl_merged_expanded_v1.json": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
              "grapheme_mtl_merged_expanded_v1.json", 69989,
              "69632f47220a788a52ce2661d096453c5655e9bf25289d89a8d832c46ee07dbf"),
    "conds.pt": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18", "conds.pt",
              107374, "6552d70568833628ba019c6b03459e77fe71ca197d5c560cef9411bee9d87f4e"),
    "Cangjie5_TC.json": ("ResembleAI/chatterbox", "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
              "Cangjie5_TC.json", 1920163,
              "7073fd9de919443ae88e0bd2449917a65fe54898a4413ed1edcc4b67f28bce8c"),
})

# how the narration is read: a little expression (exaggeration) without the wandering a high
# temperature brings; repetition_penalty is the package's default
SETTINGS = {"exaggeration": 0.4, "cfg_weight": 0.5, "temperature": 0.6,
            "repetition_penalty": 2.0, "min_p": 0.05, "top_p": 1.0}
# alternates to audition: python -m recap.chatterbox [text] writes each into data/xtts/output
VARIANTS = {  # name -> (generate() keyword arguments, use the built-in voice)
    "natural": (dict(SETTINGS), False),
    "steady": ({**SETTINGS, "exaggeration": 0.3, "temperature": 0.5}, False),
    "lively": ({**SETTINGS, "exaggeration": 0.6, "temperature": 0.8}, False),
    "builtin": (dict(SETTINGS), True),
}

_model = None             # the multilingual model (it covers English too), loaded on first use
_lock = threading.Lock()  # one line at a time: the model isn't built for parallel calls


def installed() -> bool:
    """The chatterbox-tts package can be imported (the model itself is a separate download)."""
    try:
        import chatterbox  # noqa: F401
        return True
    except ImportError:
        return False


def model_ready() -> bool:
    """The model files are here: all in data/chatterbox, or all in the Hugging Face cache."""
    if all((MODEL_DIR / f).is_file() for f in MODEL_FILES):
        return True
    try:
        from huggingface_hub import scan_cache_dir
        for repo in scan_cache_dir().repos:
            if repo.repo_id == "ResembleAI/chatterbox":
                for rev in repo.revisions:
                    if {f.file_name for f in rev.files} >= set(MODEL_FILES):
                        return True
    except Exception:
        pass
    return False


def languages() -> frozenset:
    """The language codes the multilingual model reads; empty without the package."""
    try:
        from chatterbox.mtl_tts import SUPPORTED_LANGUAGES
        return frozenset(SUPPORTED_LANGUAGES)
    except ImportError:
        return frozenset()


def voices() -> list[str]:
    """The built-in voice, then the samples in data/xtts/voices it can clone."""
    out = [BUILTIN]
    if VOICES_DIR.is_dir():
        out += sorted(p.name for p in VOICES_DIR.iterdir()
                      if p.suffix.lower() in (".wav", ".mp3", ".flac", ".ogg"))
    return out


def _get():
    global _model
    if _model is None:
        if not installed():
            raise Problem("bad", "The chatterbox-tts package isn't installed in the app's "
                                 "environment (pip install chatterbox-tts).")
        if not model_ready():
            raise Problem("voice", "Chatterbox's voice model isn't downloaded yet — "
                                   "download it from the app's first-run setup or Settings.")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        torch.set_num_threads(int(os.getenv("OMP_NUM_THREADS", "6")))
        local = MODEL_DIR if all((MODEL_DIR / f).is_file() for f in MODEL_FILES) else None
        _model = (ChatterboxMultilingualTTS.from_local(local, "cpu") if local
                  else ChatterboxMultilingualTTS.from_pretrained("cpu"))
    return _model


def _sample_path(voice: str) -> str | None:
    """The voice file to clone, or None for the built-in voice."""
    name = Path(voice or BUILTIN).name
    if not name or name == Path(BUILTIN).name:
        return None
    path = VOICES_DIR / name
    if not path.is_file():
        raise Problem("voice", f"No voice sample named {name}: put the wav/mp3 to clone "
                               f"in {VOICES_DIR}.")
    return str(path)


def _render(text: str, voice: str, language: str, settings: dict,
            builtin: bool = False) -> np.ndarray:
    with _lock:  # one line at a time: the model isn't built for parallel calls
        model = _get()
        try:
            wav = model.generate(text.strip(), language_id=language,
                                 audio_prompt_path=None if builtin else _sample_path(voice),
                                 **settings)
        except Problem:
            raise
        except Exception as e:
            raise Problem("bad", f"Chatterbox failed to read the line: {e}") from e
        rate = model.sr
    return _resample(wav.detach().cpu().numpy().astype(np.float32).flatten(), rate)


def speak(text: str, voice: str, speed: float, language: str) -> np.ndarray:
    """One narration line in the voice; mono float32 at tts.SAMPLE_RATE."""
    language = (language or "en").lower()
    known = languages()
    if known and language not in known:
        raise Problem("bad", f"Chatterbox doesn't read '{language}' (its languages: "
                             f"{', '.join(sorted(known))}).")
    return _tempo(_render(text, voice, language, SETTINGS), float(speed))


if __name__ == "__main__":
    # .venv/Scripts/python -m recap.chatterbox [text]: reads the text (or a stock line) with the
    # Settings voice and language in each VARIANTS setting, writing
    # data/xtts/output/chatterbox-<name>.wav
    import sys

    import soundfile as sf

    from .store import global_settings

    s = global_settings()
    voice = s.get("coqui_voice")
    language = (s.get("coqui_language") or "en").lower()
    text = " ".join(sys.argv[1:]).strip() or (
        "खून की नदियाँ बह रही थीं, और जिस गुरु पर उसने अपनी जान से ज़्यादा भरोसा किया, उसी ने उसकी छाती में खंजर घोंप दिया!"
        if language == "hi" else
        "The rivers ran red with blood, and the guru he trusted more than his own life drove a dagger into his chest.")
    out = VOICES_DIR.parent / "output"
    out.mkdir(parents=True, exist_ok=True)
    for name, (settings, builtin) in VARIANTS.items():
        audio = _render(text, voice, language, settings, builtin)
        path = out / f"chatterbox-{name}.wav"
        sf.write(str(path), audio, SAMPLE_RATE, subtype="PCM_16")
        print(f"{path} ({len(audio) / SAMPLE_RATE:.1f} s)")
