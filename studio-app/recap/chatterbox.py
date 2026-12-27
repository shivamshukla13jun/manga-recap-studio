"""Chatterbox (Resemble AI) read by this process (the "chatterbox" voice provider, the app's own voice): it clones
a voice from a sample file kept in the voices folder (paths.VOICES: outside the app's own folders, so a fresh copy
of the app uses the same samples), or reads with its built-in voice when "(built-in voice)" is chosen. The
model (about 3.2 GB) is read from data/chatterbox when the files are there, else downloaded
from Hugging Face on first use; it loads once and stays resident while the app runs. The
package's pinned dependencies fight the app's, so it isn't in requirements.txt: its wheels
are an add-on (addons/chatterbox — the section below). Each line becomes mono samples at
tts.SAMPLE_RATE, like the other voices."""
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from . import addon, paths, video
from .online_voices import Problem, _resample
from .store import ADDONS_DIR, DATA_ROOT
from .tts import SAMPLE_RATE

VOICES_DIR = paths.VOICES  # the voice samples it clones (wav/mp3/flac/ogg)
TESTS_DIR = DATA_ROOT / "xtts" / "output"  # what python -m recap.chatterbox reads, for listening back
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

# ---- the chatterbox-tts package itself: the add-on ------------------------------------
# Its pinned dependencies fight the app's (numpy<2, torch==2.6.0, transformers==5.2.0 — metadata
# only; it runs fine on the app's versions), so it isn't in requirements.txt. These wheels —
# chatterbox-tts and the few of its dependencies the app lacks — unpack into addons/chatterbox,
# which activate() puts on the import path before anything imports the package. Left out on
# purpose: gradio (its demo page), and spacy-pkuseg for Chinese (its pkuseg only builds from
# source); both are optional imports that warn and carry on — like pykakasi for Japanese,
# which is included anyway.
WHEELS = {  # pure-Python wheels, the same on every system
    "conformer-0.3.2-py3-none-any.whl": (
        "PyPI", "3f/7d/714601ab8d790d77d4158af743895fb999216cb02fc6283ab8e54911a887",
        "conformer-0.3.2-py3-none-any.whl", 4260,
        "b957faa683e9e75061257f77407318428f2ad0fb5262bfc2e9b55fc2fffdfa03"),
    "diffusers-0.29.0-py3-none-any.whl": (
        "PyPI", "d5/68/a84d929518c9fbd65febcedd7810203bcac393f9cddd0603ec58df7f93f7",
        "diffusers-0.29.0-py3-none-any.whl", 2213650,
        "4c194d2379644a0f7ef9b4ff12c8cf5de4c6324e811265754f08e2f839b8cedb"),
    "omegaconf-2.4.0-py3-none-any.whl": (
        "PyPI", "4f/bd/0d9f8247b0819385213d09564eda5c52d3673313c2414d51f72883ec24cd",
        "omegaconf-2.4.0-py3-none-any.whl", 254152,
        "f141a664c777582405e3cc6e0545ecc79429e79f844995b1a6e71c35946a025c"),
    "pyloudnorm-0.2.0-py3-none-any.whl": (
        "PyPI", "aa/b6/65a49a05614b2548edbba3aab118f2ebe7441dfd778accdcdce9f6567f20",
        "pyloudnorm-0.2.0-py3-none-any.whl", 10879,
        "9bb69afb904f59d007a7f9ba3d75d16fb8aeef35c44d6df822a9f192d69cf13f"),
    "s3tokenizer-0.3.0-py3-none-any.whl": (
        "PyPI", "6b/8f/ceddf749baf17405e755643e4d33c7c85bbb609a0c8cf43fc12aaea1c7ab",
        "s3tokenizer-0.3.0-py3-none-any.whl", 226368,
        "c9e93b1892a124a2c4d958ab53610a1b4433fcb4172056e2f2bd3c09cfe249a6"),
    "resemble_perth-1.0.1-py3-none-any.whl": (
        "PyPI", "77/cc/73226dd776f8e9c2975f64f4efc22988fb37e5b185ba5cccd6f2e7196954",
        "resemble_perth-1.0.1-py3-none-any.whl", 34404578,
        "65e9c37531b1a128a4a56226b75dece4521683cf3611b0b2a5ffe234f00c9342"),
    "pykakasi-2.3.0-py3-none-any.whl": (
        "PyPI", "0f/e8/11644fe823e05c583b330e9fb81e3e8fc5d079036512a8300fc157be349d",
        "pykakasi-2.3.0-py3-none-any.whl", 2395003,
        "26d21b090048ff45c6a4d8e962426b7951767216008ec30358e8a9d74af77f29"),
    "jaconv-0.5.0-py3-none-any.whl": (
        "PyPI", "3b/da/9657d637bcacdbaf6a914ce504000da5639f9d945f8d3552a940f021d6c0",
        "jaconv-0.5.0-py3-none-any.whl", 16831,
        "2914114fe761ca49fc7089e25e6ad4a400c26f262ffce84e13b176916b71610a"),
    "deprecated-1.3.1-py2.py3-none-any.whl": (
        "PyPI", "84/d0/205d54408c08b13550c733c4b85429e7ead111c7f0014309637425520a9a",
        "deprecated-1.3.1-py2.py3-none-any.whl", 11298,
        "597bfef186b6f60181535a29fbe44865ce137a5079f295b479886c82729d5f3f"),
    "importlib_metadata-10.2.0-py3-none-any.whl": (
        "PyPI", "7f/61/0c0fae37eb561d8fddb788cbae0f227051628d70d67498a8a116c1f547d7",
        "importlib_metadata-10.2.0-py3-none-any.whl", 34109,
        "c7a4bf1c7479601f6b8e437cfc14f4f77028ba62a8f34ae95cd93d9774dfba51"),
    "lazy_importer-0.1.0-py3-none-any.whl": (
        "PyPI", "0a/28/7ded071d0975dcc6d5d106ffbf7b3ca420f7caa3b8a235fa604b6e37032a",
        "lazy_importer-0.1.0-py3-none-any.whl", 12580,
        "bd93fab7bef18e842eea02b839410954d37889140dc64ca4d9680aec6880c739"),
    "zipp-4.1.2-py3-none-any.whl": (
        "PyPI", "b8/44/7bd2007260da11cccca29ba2d4c345f1287aa663db38ee7cefeabf6386a5",
        "zipp-4.1.2-py3-none-any.whl", 10581,
        "b30cb6cd253122169c47de245ca24a86bac2a5d3802ba15bf7ba6414eb9e144d"),
    "chatterbox_tts-0.1.7-py3-none-any.whl": (
        "PyPI", "54/37/11a7f06983bfd5ebba71eb2caa6660941b17b31f3c49d4a5fe9e1e804d31",
        "chatterbox_tts-0.1.7-py3-none-any.whl", 108543,
        "83782500e3ad4e7c919132e9d7eb8755f29f57c5bde5ec48c655ca23a4eb113c"),
}
# the compiled wheels (onnx, and the ml_dtypes it imports) for the app's own Python 3.12, 64-bit Windows
WINDOWS_WHEELS = {
    "ml_dtypes-0.7.0-cp312-cp312-win_amd64.whl": (
        "PyPI", "60/21/3ca0cb91c528d6250d356e62645d868dc3276cb701cc194a2ae40ca99a83",
        "ml_dtypes-0.7.0-cp312-cp312-win_amd64.whl", 463335,
        "0b1d09c91aaa6f38052521d5377cecb1523f50d4aee7783183a955a6544b8ad6"),
    "onnx-1.24.0-cp312-abi3-win_amd64.whl": (
        "PyPI", "42/77/2f0039edf0a058ae0c7fc4fdb6e1702c816e513fdab689750584c66bbedd",
        "onnx-1.24.0-cp312-abi3-win_amd64.whl", 3145398,
        "98c0b35d11f6d458467e133c577e8787333035b21ca43f3d8d39324e57ea4802"),
}
# the same for 64-bit Linux (manylinux: glibc 2.28 or newer, as the AppImage needs anyway)
LINUX_WHEELS = {
    "ml_dtypes-0.7.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl": (
        "PyPI", "98/cc/d6949ae90ff708e8b9f1889f4e6bdb74c31b2603fa29936a97b52dd784fa",
        "ml_dtypes-0.7.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl", 463670,
        "3c4e47f553a04d33886160a9600e2313e5bee8c1c3da997baa23c8fecbfab189"),
    "onnx-1.24.0-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl": (
        "PyPI", "17/56/cf9846763395fcc7b0012b422321c94e74f8ee28c7be606bb8c80887004b",
        "onnx-1.24.0-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl", 4168355,
        "da67a0d13099bcaf833890bc173e1a5b69687259188e8f56f7e497e2a2156c78"),
}
LINUX = sys.platform.startswith("linux")
PKG = addon.Download(ADDONS_DIR / "chatterbox", {**WHEELS, **(LINUX_WHEELS if LINUX else WINDOWS_WHEELS)},
                     url="https://files.pythonhosted.org/packages/{rev}/{path}", unzip=True)
SUPPORTED = sys.version_info[:2] == (3, 12) and (
    (sys.platform == "win32" and platform.machine().lower() == "amd64")
    or (LINUX and platform.machine().lower() == "x86_64"))


def activate() -> None:
    """Put the downloaded package on the import path: at startup (recap/__main__.py) before anything can
    import it, and again on first use so a mid-session install takes effect without a restart. A folder
    left without its installed mark (removed while loaded, or a download cut off) is deleted instead."""
    folder = PKG.folder
    if "chatterbox" in sys.modules or not folder.exists() or PKG.state["state"] == "installing":
        return
    if PKG.installed():
        if str(folder) not in sys.path:
            sys.path.append(str(folder))  # appended: the app's own packages win whatever they share
    else:
        shutil.rmtree(folder, ignore_errors=True)


def _pkg_loaded() -> bool:
    """Whether this run's chatterbox package came from the add-on folder."""
    mod = sys.modules.get("chatterbox")
    try:
        return bool(mod) and Path(mod.__file__).resolve().is_relative_to(PKG.folder.resolve())
    except (TypeError, OSError):
        return False


def pkg_status() -> dict:
    """The package add-on for first-run setup. supported: its compiled wheels fit this Python."""
    return {**PKG.status(), "supported": SUPPORTED, "loaded": _pkg_loaded(), "folder": str(PKG.folder)}


def pkg_install() -> dict:
    if not SUPPORTED:
        raise ValueError("The Chatterbox add-on is made for the app's own Python (3.12, 64-bit Windows or "
                         "Linux)")
    PKG.folder.parent.mkdir(parents=True, exist_ok=True)
    PKG.start()
    return pkg_status()


def pkg_remove() -> dict:
    """Remove the add-on's files. While this run has the package loaded they can't be deleted: then only
    its installed mark goes, so the next start deletes the rest (activate)."""
    if _pkg_loaded():
        PKG.marker.unlink(missing_ok=True)
        PKG.state.update(state="idle", progress=0.0, message="Removed", error=None)
    else:
        PKG.remove()
    return pkg_status()


# how the narration is read: a little expression (exaggeration) without the wandering a high
# temperature brings; repetition_penalty is the package's default
# (the package's own default expression, 0.5 — 0.4 read flat; a lower cfg_weight lets the voice take its own pace
# and pauses instead of rushing evenly through the words, which is much of what sounds robotic; the voice check
# catches a take that wanders)
SETTINGS = {"exaggeration": 0.5, "cfg_weight": 0.4, "temperature": 0.65,
            "repetition_penalty": 2.0, "min_p": 0.05, "top_p": 1.0}
# a long line is read a few sentences at a time: one take of 20-30 s drifts flat and even towards its end
CHUNK = 200          # characters a take reads, about (sentences are kept whole)
PAUSE = {"।": 0.32, ".": 0.32, "!": 0.32, "?": 0.32, "…": 0.4}  # seconds between takes, by how a sentence ends
COMMA_PAUSE = 0.18   # between takes of one long sentence cut at a comma
FADE = 0.012         # seconds faded in and out at each take's edges (no clicks where they meet)
QUIET_DB = -45.0     # quieter than this under a take's peak: the silence trimmed from its ends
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
    """The chatterbox-tts package can be imported — the add-on, activated now if needed. The model
    itself is a separate download."""
    activate()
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
    """The built-in voice, then the samples in the voices folder it can clone."""
    out = [BUILTIN]
    if VOICES_DIR.is_dir():
        out += sorted(p.name for p in VOICES_DIR.iterdir()
                      if p.suffix.lower() in (".wav", ".mp3", ".flac", ".ogg"))
    return out


def _get():
    global _model
    if _model is None:
        if not installed():
            raise Problem("bad", "The chatterbox-tts package isn't installed in the app — it "
                                 "installs from the app's first-run setup.")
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


# a voice sped up or slowed down: WSOLA cuts the take into tiny pieces and re-joins them — nothing is
# re-synthesized, so the clone still sounds like itself (spectral methods like Rubber Band or atempo
# keep the pitch but re-process the texture, which reads as "not my voice" on speech). The ffmpeg path
# is the fallback for when audiotsm isn't installed.
RUBBERBAND = ("rubberband=tempo={factor}:transients=crisp:detector=soft:phase=laminar:formant=preserved"
              ":pitchq=quality:channels=together")


def _atempo(factor: float) -> str:
    filters, remaining = [], factor
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining}")
    return ",".join(filters)


def _wsola(audio: np.ndarray, factor: float) -> np.ndarray | None:
    """WSOLA speed change via audiotsm; None when it isn't installed or can't run."""
    try:
        from audiotsm import wsola
        from audiotsm.io.array import ArrayReader, ArrayWriter
        data = np.ascontiguousarray(audio.reshape(1, -1), dtype=np.float64)
        reader, writer = ArrayReader(data), ArrayWriter(1)
        wsola(channels=1, speed=factor).run(reader, writer)
        return writer.data.flatten().astype(np.float32)
    except Exception as e:
        logging.getLogger(__name__).warning("WSOLA speed change failed (%s); ffmpeg is used instead", e)
        return None


def _tempo(audio: np.ndarray, factor: float) -> np.ndarray:
    """The take sped up or slowed down without touching the voice's character (WSOLA, else ffmpeg)."""
    if abs(factor - 1.0) < 1e-3 or not len(audio):
        return audio
    out = _wsola(audio, factor)
    if out is not None and len(out):
        return out
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        return audio
    with tempfile.TemporaryDirectory(prefix="voice-") as d:
        src, dst = Path(d) / "in.wav", Path(d) / "out.wav"
        sf.write(src, audio, SAMPLE_RATE, subtype="PCM_16")
        for af in (RUBBERBAND.format(factor=factor), _atempo(factor)):
            r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-filter:a", af, str(dst)],
                               capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0:
                break
        else:
            raise subprocess.CalledProcessError(r.returncode, "ffmpeg", stderr=r.stderr)
        out, _ = sf.read(dst, dtype="float32")
    return out


def chunks(text: str) -> list[tuple[str, float]]:
    """A line in takes of about CHUNK characters, whole sentences each (a sentence longer than that cut at its
    commas): [(text, seconds of pause after it)]."""
    sentences = [s.strip() for s in re.findall(r"[^।.!?…]+[।.!?…]*[\"'”’]*", text.strip()) if s.strip()]
    parts = []
    for s in sentences:
        if len(s) <= CHUNK * 1.3:
            parts.append((s, PAUSE.get(s.rstrip("\"'”’")[-1:], COMMA_PAUSE)))
            continue
        bits, cur = [b.strip() for b in re.split(r"(?<=[,;:])\s+", s) if b.strip()], ""
        for b in bits:
            if cur and len(cur) + len(b) > CHUNK:
                parts.append((cur, COMMA_PAUSE))
                cur = ""
            cur = f"{cur} {b}".strip()
        parts.append((cur, PAUSE.get(cur.rstrip("\"'”’")[-1:], COMMA_PAUSE)))
    out = []
    for s, pause in parts:  # short sentences go together into one take
        if out and len(out[-1][0]) + len(s) < CHUNK:
            out[-1] = (f"{out[-1][0]} {s}", pause)
        else:
            out.append((s, pause))
    return out or [(text.strip(), 0.0)]


def _edges(audio: np.ndarray) -> np.ndarray:
    """A take with the silence at its ends trimmed (a little kept) and its edges faded."""
    hop = SAMPLE_RATE // 100
    n = len(audio) // hop
    if n > 2:
        rms = np.sqrt(np.mean(audio[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9
        loud = np.nonzero(20 * np.log10(rms / rms.max()) > QUIET_DB)[0]
        if len(loud):
            audio = audio[max(0, loud[0] * hop - hop * 4):min(len(audio), (loud[-1] + 1) * hop + hop * 8)]
    k = min(int(FADE * SAMPLE_RATE), len(audio) // 2)
    if k:
        ramp = np.linspace(0, 1, k, dtype=np.float32)
        audio = audio.copy()
        audio[:k] *= ramp
        audio[-k:] *= ramp[::-1]
    return audio


def speak(text: str, voice: str, speed: float, language: str) -> np.ndarray:
    """One narration line in the voice; mono float32 at tts.SAMPLE_RATE. A long line is read in a few takes,
    joined with the pause its sentences end on."""
    language = (language or "en").lower()
    known = languages()
    if known and language not in known:
        raise Problem("bad", f"Chatterbox doesn't read '{language}' (its languages: "
                             f"{', '.join(sorted(known))}).")
    takes = chunks(text) if len(text.strip()) > CHUNK * 1.3 else [(text, 0.0)]
    if len(takes) == 1:
        return _tempo(_edges(_render(text, voice, language, SETTINGS)), float(speed))
    parts = []
    for k, (part, pause) in enumerate(takes):
        parts.append(_edges(_render(part, voice, language, SETTINGS)))
        if k < len(takes) - 1:
            parts.append(np.zeros(int(pause * SAMPLE_RATE), np.float32))
    return _tempo(np.concatenate(parts), float(speed))


if __name__ == "__main__":
    # .venv/Scripts/python -m recap.chatterbox [text]: reads the text (or a stock line) with the
    # Settings voice and language in each VARIANTS setting, writing
    # data/xtts/output/chatterbox-<name>.wav
    from .store import global_settings

    s = global_settings()
    voice = s.get("chatterbox_voice")
    language = (s.get("chatterbox_language") or "en").lower()
    text = " ".join(sys.argv[1:]).strip() or (
        "खून की नदियाँ बह रही थीं, और जिस गुरु पर उसने अपनी जान से ज़्यादा भरोसा किया, उसी ने उसकी छाती में खंजर घोंप दिया!"
        if language == "hi" else
        "The rivers ran red with blood, and the guru he trusted more than his own life drove a dagger into his chest.")
    out = TESTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    for name, (settings, builtin) in VARIANTS.items():
        audio = _render(text, voice, language, settings, builtin)
        path = out / f"chatterbox-{name}.wav"
        sf.write(str(path), audio, SAMPLE_RATE, subtype="PCM_16")
        print(f"{path} ({len(audio) / SAMPLE_RATE:.1f} s)")
