"""A sound on the generated voice: EQ and dynamics presets applied when the video is put together, and
to a copy for the Script page's Play so you can listen first (Settings on a scene's line: Voice filter).

Nothing is written over a line's own audio file — the filtered copy sits in the project's
audio/filtered/ folder (<line>@<filter>.wav), so turning the filter off or picking another never loses
the voice as it was made. Lines said from your own recording (audio_source "recording") are left
alone: the recording is already your voice, kept as you recorded it.
"""
import subprocess
from pathlib import Path

# name -> (label, ffmpeg -af chain). Chains are kept gentle: they clean up and shape the generated
# voice, not disguise it. "makeup" in acompressor restores the level the compression took away.
PRESETS = {
    "off":    ("Off", ""),
    "clean":  ("Clean",   "highpass=f=80,lowpass=f=14000,acompressor=threshold=-20dB:ratio=3:attack=10:release=150:makeup=2dB"),
    "warm":   ("Warm",    "highpass=f=60,bass=g=3:f=150,lowpass=f=11000,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=250:makeup=2dB"),
    "bright": ("Bright",  "highpass=f=100,equalizer=f=2500:t=q:w=1.2:g=3,equalizer=f=8000:t=q:w=1:g=2,acompressor=threshold=-18dB:ratio=3:attack=8:release=180:makeup=3dB"),
    "deep":   ("Deep",    "bass=g=5:f=120:w=0.8,treble=g=-2:f=6000,acompressor=threshold=-18dB:ratio=3:attack=15:release=250:makeup=2dB"),
    "loud":   ("Loud",    "acompressor=threshold=-24dB:ratio=6:attack=5:release=100:makeup=6dB,alimiter=limit=0.95:level=false"),
}

# FFmpeg writes to a temp file first (partial output never lands where the cache is read from),
# then moves it into place — same pattern as trim._copy_name's copies.
def _chain(name: str) -> str:
    return PRESETS.get(name, PRESETS["off"])[1]


def wanted(settings: dict) -> str:
    """The chosen filter's name, or "" for off/an unknown one."""
    name = settings.get("voice_filter", "off")
    return name if _chain(name) else ""


def filtered(src, name: str, project_dir, ffmpeg: str | None = None) -> Path:
    """src filtered through the preset into audio/filtered/, made once and reused until src is
    rewritten (a re-voiced line filters again: the copy is older then)."""
    from . import video
    ffmpeg = ffmpeg or video.find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(video.FFMPEG_MISSING)
    cache = Path(project_dir) / "audio" / "filtered"
    cache.mkdir(parents=True, exist_ok=True)
    src, out = Path(src), cache / f"{src.stem}@{name}.wav"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    tmp = out.with_suffix(".tmp.wav")
    r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-af", _chain(name),
                        "-ac", "1", "-ar", "44100", str(tmp)], capture_output=True, text=True)
    if r.returncode or not tmp.exists():
        raise RuntimeError(f"ffmpeg: voice filter '{name}' failed: {r.stderr.strip()[:300]}")
    tmp.replace(out)
    return out


def apply(items: list, settings: dict, project_dir) -> int:
    """Swap each render item's line audio for its filtered copy (video.py reads the path it's given,
    so pieces get the filtered sound and piece_signature stats it — the cache follows the choice).
    Lines from your own recording are passed over. Returns how many lines were filtered."""
    name = wanted(settings)
    if not name:
        return 0
    done = 0
    for it in items:
        spots = it.get("scenes") or [] if it.get("type") == "strip" else [it]
        for spot in spots:
            if spot.get("audio") and not spot.get("recorded"):
                spot["audio"] = filtered(spot["audio"], name, project_dir)
                done += 1
    return done
