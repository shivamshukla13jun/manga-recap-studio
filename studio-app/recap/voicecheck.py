"""The voice check: each generated narration line is listened to and compared with its script, before the video.

Speech recognition is Vosk (it runs on this computer): its small Hindi model for narration written in Devanagari
(44 MB from alphacephei.com, downloaded the first time it's needed), the small English one (voiceover.py) for
English narration. What it heard is lined up with the line's words:

- words said before the first or after the last word of the script (a voice running on, mumbling or breathing at
  the end) and long silence at either end are cut off — the line is kept, only shorter;
- a line where too few of its words were heard, where a run of words not in the script is said in the middle, or
  with a long silence inside is made again (a fresh take: the voice samples, so it comes out differently) and
  checked again, up to a few times; the best take is kept, and one that never passes is flagged for a listen.

Names and English words read in a Hindi line are often heard as other words: those count as read (the same number
of words in their place), not as extra speech. Without a recognizer for the narration's script (Hinglish written in
Latin letters, say), only the silence at the ends is cut and a line far slower or faster than the project's voice
usually reads is made again.
"""
import difflib
import json
import re
import threading
import unicodedata

import numpy as np

from . import addon, store, voiceover

HINDI_MODEL = "vosk-model-small-hi-0.22"
HINDI = addon.Download(store.ADDONS_DIR / "vosk-hi", {
    f"{HINDI_MODEL}.zip": ("", "", f"{HINDI_MODEL}.zip", 44458845,
                           "7c50a10866889f0ac21d912c20537a055a597ed09fc1d3e5bcd798f9f0017e48"),
}, url="https://alphacephei.com/vosk/models/{path}", unzip=True)

GOOD = 0.5          # share of a line's words heard, below which it's made again
EXTRA_RUN = 4       # this many words in a row, not in the script, in the middle of a line: made again
GAP = 2.0           # seconds of silence between two words inside a line: made again
LEAD, TAIL = 0.15, 0.35  # kept before the first word and after the last when the ends are cut
CUT_MIN = 0.5       # an end is cut only when it would lose more than this many seconds
SLOW, FAST = 1.7, 0.5  # without a recognizer: a line this much slower/faster than the voice's usual pace
SILENT_DB = -42.0   # without a recognizer: quieter than this (below the line's peak) counts as silence

_models: dict = {}
_lock = threading.Lock()


def hindi_installed() -> bool:
    return HINDI.installed() and (HINDI.folder / HINDI_MODEL).is_dir()


def _devanagari(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum("\u0900" <= c <= "\u097f" for c in letters) / len(letters) > 0.5


def language(text: str, settings: dict) -> str | None:
    """Which recognizer can check this line: "hi", "en", or None (none fits its script)."""
    if _devanagari(text):
        return "hi"
    lang = (settings.get("narration_language") or "").strip().lower()
    return "en" if (not lang or lang.startswith("english")) else None


def available(lang: str | None) -> bool:
    return {"hi": hindi_installed, "en": voiceover.installed}.get(lang, lambda: False)()


def _model(lang: str):
    import vosk
    with _lock:
        if lang not in _models:
            vosk.SetLogLevel(-1)
            folder = HINDI.folder / HINDI_MODEL if lang == "hi" else voiceover.DOWNLOAD.folder / voiceover.MODEL
            _models[lang] = vosk.Model(str(folder))
        return _models[lang]


def _hear(samples: np.ndarray, rate: int, lang: str) -> list[dict]:
    import vosk
    rec = vosk.KaldiRecognizer(_model(lang), voiceover.RATE)
    rec.SetWords(True)
    n = int(len(samples) * voiceover.RATE / rate)
    pcm = np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples) if n else samples
    rec.AcceptWaveform((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    return json.loads(rec.FinalResult()).get("result", [])


def _norm(word: str) -> str:
    """A Hindi word as the recognizer may spell it: no nukta, chandrabindu as anusvara."""
    word = unicodedata.normalize("NFC", word).replace("\u093c", "").replace("\u0901", "\u0902")
    return unicodedata.normalize("NFC", word)


def tokens(text: str, lang: str) -> list[str]:
    if lang == "en":
        return voiceover.tokens(text)
    return [_norm(w) for w in re.split(r"[\s.,!?।॥…\-—–\"'“”‘’:;()\[\]]+", text.lower()) if w]


def _latin(word: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9']+", word))


def _ends(samples: np.ndarray, rate: int) -> tuple[float, float]:
    """Where sound starts and stops (seconds), by loudness: 20 ms frames above SILENT_DB under the peak."""
    hop = max(1, rate // 50)
    n = len(samples) // hop
    if not n:
        return 0.0, len(samples) / rate
    rms = np.sqrt(np.mean(samples[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9
    loud = np.nonzero(20 * np.log10(rms / rms.max()) > SILENT_DB)[0]
    if not len(loud):
        return 0.0, len(samples) / rate
    return loud[0] * hop / rate, (loud[-1] + 1) * hop / rate


def check(samples: np.ndarray, rate: int, text: str, settings: dict, pace: float | None = None) -> dict:
    """How a take of this line sounds: {"ok", "why", "score", "match", "cut": (start, end) seconds to keep}.
    pace: the voice's usual seconds per character (the check without a recognizer)."""
    total = len(samples) / rate
    lang = language(text, settings)
    if not available(lang):
        a, b = _ends(samples, rate)
        cut = (a - LEAD if a - LEAD > CUT_MIN else 0.0, b + TAIL if total - (b + TAIL) > CUT_MIN else total)
        out = {"ok": True, "why": "", "score": 1.0, "match": None, "cut": cut, "heard_by": None}
        chars = len(re.sub(r"\s+", "", text))
        if pace and chars >= 20:
            ratio = (cut[1] - cut[0]) / (chars * pace)
            if ratio > SLOW or ratio < FAST:
                out.update(ok=False, score=-abs(np.log(ratio)),
                           why=f"{'slower' if ratio > 1 else 'faster'} than the voice usually reads ({ratio:.1f}×)")
        return out
    heard = _hear(samples, rate, lang)
    words = tokens(text, lang)
    said = [_norm(w["word"]) if lang == "hi" else w["word"] for w in heard]
    at = [None] * len(heard)  # the script word each word heard stands for (read right, or misheard), else None
    equal = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, words, said, autojunk=False).get_opcodes():
        if op == "equal":
            equal += i2 - i1
            at[j1:j2] = range(i1, i2)
        elif op == "replace":  # misheard words: as many as the script has there count as read
            for k, j in enumerate(range(j1, min(j2, j1 + (i2 - i1)))):
                at[j] = i1 + k
    kept = [i is not None for i in at]
    counted = [w for w in words if not (lang == "hi" and _latin(w))]  # English words in a Hindi line: not counted
    latin = len(words) - len(counted)
    match = min(1.0, equal / len(counted)) if counted else 1.0
    idx = [j for j, k in enumerate(kept) if k]
    out = {"ok": True, "why": "", "match": round(match, 2), "heard_by": lang, "cut": (0.0, total)}
    if not idx:
        out.update(ok=False, why="none of its words were heard", score=-1.0)
        return out
    first, last = idx[0], idx[-1]
    a = max(0.0, heard[first]["start"] - LEAD)
    b = min(total, heard[last]["end"] + TAIL)
    # an end is cut only where the script's own first (last) words were heard: a line whose last words weren't
    # recognized keeps everything after the last word heard, which may be them
    out["cut"] = (a if a > CUT_MIN and at[first] <= 1 else 0.0,
                  b if total - b > CUT_MIN and at[last] >= len(words) - 2 else total)
    run = worst = 0
    for j in range(first, last + 1):
        run = 0 if kept[j] else run + 1
        worst = max(worst, run)
    gaps = [heard[idx[k + 1]]["start"] - heard[idx[k]]["end"] for k in range(len(idx) - 1)]
    gap = max(gaps, default=0.0)
    why = []
    if len(counted) >= 4 and match < GOOD:
        why.append(f"only {int(match * 100)}% of its words were heard")
    if worst >= EXTRA_RUN + (latin > 0):
        why.append(f"{worst} words not in the script are said inside it")
    if gap > GAP:
        why.append(f"a {gap:.1f} s silence inside it")
    out.update(ok=not why, why="; ".join(why), score=match - 0.05 * worst - (0.3 if gap > GAP else 0.0))
    return out


def trimmed(samples: np.ndarray, rate: int, cut) -> np.ndarray:
    a, b = cut
    return samples[int(a * rate):int(b * rate)]
