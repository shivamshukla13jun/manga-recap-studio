"""Demo of the cinematic camera and the scene changes: six panels rendered as a landscape and a portrait video.

    python tools/demo_fx.py                       panels from your first project (or made-up ones when there are none)
    python tools/demo_fx.py --panels "C:\\folder"  six panels from a folder of pictures
    python tools/demo_fx.py --look bw_rain         with a look drawn over every frame

Writes fx-landscape.mp4 and fx-portrait.mp4 (and their .srt and .wav) into --out, a temp folder by default.
"""
import argparse
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from recap import store, video  # noqa: E402

DATA = APP / "data" / "projects"


def panels_from(folder: Path) -> list[Path]:
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
    if len(files) <= 6:
        return files
    return [files[i] for i in np.linspace(0, len(files) - 1, 6).astype(int)]


def find_panels() -> list[Path]:
    for folder in sorted(DATA.glob("*/panels")):
        if len(list(folder.iterdir())) >= 6:
            return panels_from(folder)
    return []


def made_up(out: Path) -> list[Path]:
    """Six plain panels (a figure, a bubble and speed lines), for a machine with no project."""
    out.mkdir(parents=True, exist_ok=True)
    shapes = [(900, 1300), (1400, 800), (1000, 1000), (800, 1200), (1500, 900), (1100, 1400)]
    paths = []
    for i, (w, h) in enumerate(shapes):
        im = Image.new("RGB", (w, h), (235, 232, 222))
        d = ImageDraw.Draw(im)
        d.ellipse([w * 0.38, h * 0.18, w * 0.62, h * 0.42], fill=(60, 60, 70))
        d.rectangle([w * 0.3, h * 0.42, w * 0.7, h * 0.9], fill=(90, 40, 40) if i % 2 else (40, 70, 110))
        for k in range(14):
            d.line([(w * 0.5, h * 0.6), (w * (k / 13), 0 if k % 2 else h)], fill=(120, 120, 120), width=3)
        d.rounded_rectangle([w * 0.05, h * 0.05, w * 0.4, h * 0.14], radius=20, fill="white", outline="black", width=4)
        p = out / f"panel-{i + 1}.png"
        im.save(p)
        paths.append(p)
    return paths


def render_orientation(panels: list[Path], orientation: str, look: str, out: Path) -> Path:
    settings = {**store.DEFAULT_SETTINGS, "orientation": orientation, "resolution": 1080, "fps": 30,
                "video_encoder": "cpu", "video_workers": 2, "min_panel_seconds": 3.0,
                "transition_seconds": 0.4, "transition_style": "mixed", "scene_look": look}
    items = [{"type": "scene", "images": [str(p)], "narration": "", "audio": None, "effect": "cinematic",
              "focus": None, "bubbled": None} for p in panels]
    video_path, _ = video.render(items, out, settings, stem=f"fx-{orientation}")
    return video_path


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--panels", type=Path, help="a folder of pictures to take six panels from")
    ap.add_argument("--look", default="none", choices=["none", "bw", "rain", "bw_rain"])
    ap.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "recap-fx-demo")
    args = ap.parse_args()
    panels = panels_from(args.panels) if args.panels else find_panels()
    if not panels:
        print("No panels found in data/projects: making six made-up ones.")
        panels = made_up(args.out / "panels")
    print("panels:", *[p.name for p in panels], sep="\n  ")
    for orientation in ("landscape", "portrait"):
        print(orientation, "->", render_orientation(panels, orientation, args.look, args.out))


if __name__ == "__main__":
    main()
