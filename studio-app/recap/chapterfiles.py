"""Each chapter's own folder, made after every render: output/chapters/<chapter>/ holds that chapter's video
(with the music, as in the whole one), its subtitles, its narration as one WAV, its script, each line's voice
(voice/) and the pictures its scenes show (pictures/). The numbers match: line 007 in the script is
voice/007.wav and pictures/007-1.png.

chapter.json lists what the app put there and from which piece it was made: a chapter that hasn't changed
since is left as it is, and only the files listed are replaced, so anything of yours in the folder stays."""
import json
import re
import shutil
from pathlib import Path

from . import video

RECORD = "chapter.json"


def folder_names(names: list[str]) -> list[str]:
    """A folder name Windows takes for each chapter, no two the same."""
    out, seen = [], set()
    for k, name in enumerate(names, 1):
        base = re.sub(r'[<>:"/\|?*\x00-\x1f]', "_", name)[:60].strip(" .") or f"Chapter {k}"
        cand, n = base, 2
        while cand.lower() in seen:
            cand, n = f"{base} ({n})", n + 1
        seen.add(cand.lower())
        out.append(cand)
    return out


def _lines(items) -> list[tuple[int, dict, list]]:
    """[(number, what's said, its pictures)]: the title card is 0, the scenes used count from 1."""
    out, n = [], 0
    for it in items:
        if it.get("type") == "intro":
            out.append((0, it, []))
            continue
        spots = [sc for sc in it["scenes"] if sc.get("enabled", True)] if it.get("type") == "strip" else [it]
        for spot in spots:
            n += 1
            out.append((n, spot, list(dict.fromkeys(spot.get("images") or []))))
        if it.get("type") == "strip":  # a scrolling chapter shows its pages, not a picture per scene
            out += [(k, {}, [page[0]]) for k, page in enumerate(it["pages"], 1)]
    return out


def _record(folder: Path) -> dict:
    try:
        return json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(folder: Path, name: str, chapter: dict, piece: Path, made_from: list, music, cancelled) -> None:
    for old in _record(folder).get("files") or []:
        (folder / old).unlink(missing_ok=True)
    (folder / RECORD).unlink(missing_ok=True)  # back once everything is in place
    out = video._join_part(video.find_ffmpeg(), name, [(chapter["name"], piece)], folder, cancelled, None, music)
    out["chapters"].unlink(missing_ok=True)  # (YouTube's chapter list: a single chapter has none)
    files, script = [out[k].name for k in ("video", "srt", "wav")], [chapter["name"], ""]
    for n, spot, pictures in _lines(chapter["items"]):
        if cancelled and cancelled():
            raise InterruptedError("cancelled")
        if (spot.get("narration") or "").strip():
            script += [f"{n:03}  {spot['narration'].strip()}", ""]
        copies = [(spot["audio"], f"voice/{n:03}")] if spot.get("audio") else []
        copies += [(src, f"pictures/{n:03}-{k}") for k, src in enumerate(pictures, 1)]
        for src, to in copies:
            src = Path(src)
            if src.is_file():
                rel = to + src.suffix
                (folder / rel).parent.mkdir(exist_ok=True)
                shutil.copyfile(src, folder / rel)
                files.append(rel)
    (folder / "script.txt").write_text("\n".join(script), encoding="utf-8")
    files.append("script.txt")
    (folder / RECORD).write_text(json.dumps(
        {"chapter": chapter["name"], "seconds": round(out["seconds"], 1), "made_from": made_from, "files": files},
        ensure_ascii=False, indent=1), encoding="utf-8")


def save(plan, names, pieces, out_dir: Path, music=None, music_key=None, progress=None, cancelled=None) -> int:
    """Bring every chapter's folder in out_dir up to date with its piece (see video.render_chapters): how many
    were made. plan: the chapters rendered, names: their folders' names; music_key changes when the music does."""
    made = 0
    for k, (chapter, name, piece) in enumerate(zip(plan, names, pieces)):
        if progress:
            progress(k, len(plan), chapter["name"])
        folder, made_from = out_dir / name, [Path(piece).name, music_key]
        done = _record(folder)
        if done.get("made_from") == made_from and all((folder / f).is_file() for f in done["files"]):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        _save(folder, name, chapter, piece, made_from, music, cancelled)
        made += 1
    return made
