"""Install Magi v2 (speaker detection) outside the Recap Studio app, as its own thing.

Magi gets its own Python environment and its own model cache in a folder you pick — nothing
inside Recap Studio's data, so the app can never wipe it and it survives reinstalls. When it's
done it leaves a one-line note (data\\addons\\magi_home.txt) pointing the app at the folder;
delete that note and the app simply stops using it. Nothing of yours is touched.

    python install.py                    # into a "magi" folder next to Recap Studio
    python install.py --dir D:\\magi      # anywhere else
    python install.py --device cuda      # NVIDIA build of PyTorch (default: CPU)

Magi v2's license allows personal, research, non-commercial and not-for-profit use only
(huggingface.co/ragavsachdeva/magiv2). By running this you agree to that.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# the versions Recap Studio was tested with (recap/magi.py); scipy and networkx need Python 3.12+,
# on 3.11 the nearest versions that build are used
TORCH = {"cuda": (["torch==2.11.0+cu128", "torchvision==0.26.0+cu128"], "https://download.pytorch.org/whl/cu128"),
         "cpu": (["torch==2.11.0+cpu", "torchvision==0.26.0+cpu"], "https://download.pytorch.org/whl/cpu")}
PACKAGES = ["transformers==4.46.3", "timm==1.0.30", "einops==0.8.2", "shapely==2.2.0", "pulp==2.9.0",
            "scipy==1.17.1; python_version<'3.12'", "scipy==1.18.1; python_version>='3.12'",
            "networkx==3.6; python_version<'3.12'", "networkx==3.7; python_version>='3.12'",
            "matplotlib==3.11.2", "pillow<13", "numpy<2.3"]
REPO, REVISION = "ragavsachdeva/magiv2", "fbc890fec52977142e8ee00bfe26e9458b65517c"  # recap/magi_worker.py's pins
TROCR, TROCR_REVISION = "microsoft/trocr-base-printed", "93450be3f1ed40a930690d951ef3932687cc1892"
LICENSE = ("Magi v2 is by Ragav Sachdeva, Gyungin Shin and Andrew Zisserman (University of Oxford). Its license "
           "allows personal, research, non-commercial and not-for-profit use only; any other use needs the "
           "author's permission (huggingface.co/ragavsachdeva/magiv2).")
REPO_ROOT = Path(__file__).resolve().parents[2]  # tools/magi/install.py -> the Recap Studio checkout
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def env_python(home: Path) -> Path:
    return home / "env" / "Scripts" / "python.exe" if os.name == "nt" else home / "env" / "bin" / "python"


def run(cmd: list, env=None):
    print("$", " ".join(str(c) for c in cmd[:3]), "…", flush=True)
    proc = subprocess.run(cmd, env=env, creationflags=NO_WINDOW)
    if proc.returncode:
        raise SystemExit(f"failed (exit {proc.returncode}): {' '.join(str(c) for c in cmd)}")


def download_models(home: Path):
    """Fetch Magi v2 and the text reader's tokenizer into home\\hf, like the app's worker does
    (recap/magi_worker.py download). HF_HUB_DISABLE_SYMLINKS: symlinks need admin on Windows."""
    snippet = (
        "from huggingface_hub import snapshot_download;"
        f"snapshot_download({REPO!r}, revision={REVISION!r});"
        f"snapshot_download({TROCR!r}, revision={TROCR_REVISION!r}, allow_patterns=['*.json','*.txt'])"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    env.update(HF_HOME=str(home / "hf"), HF_HUB_DISABLE_SYMLINKS="1")
    run([str(env_python(home)), "-c", snippet], env=env)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", help="where Magi lives (default: a 'magi' folder next to this Recap Studio)")
    ap.add_argument("--device", choices=["cpu", "cuda"], default="cpu",
                    help="which PyTorch build to install (default: cpu; cuda needs an NVIDIA card)")
    ap.add_argument("--no-pointer", action="store_true",
                    help="don't leave the note that points Recap Studio at this copy")
    args = ap.parse_args()

    home = Path(args.dir).expanduser().resolve() if args.dir else REPO_ROOT.parent / "magi"
    print(LICENSE, "\n")
    print(f"Installing Magi into {home} ({args.device} build)\n")
    home.mkdir(parents=True, exist_ok=True)
    py = env_python(home)

    run([sys.executable, "-m", "venv", str(home / "env")])
    run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "pip>=24.1"])
    names, index = TORCH[args.device]
    print(f"PyTorch ({args.device} build; this is the big download)…")
    run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--index-url", index, *names])
    run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", *PACKAGES])
    print("Magi v2 and the text reader…")
    download_models(home)

    size = sum(f.stat().st_size for f in home.rglob("*") if f.is_file())
    (home / "installed.json").write_text(
        json.dumps({"device": args.device, "installed_at": time.time(),
                    "size_gb": round(size / 1e9, 1), "by": "tools/magi/install.py"}), encoding="utf-8")
    if not args.no_pointer:
        pointer = REPO_ROOT / "data" / "addons" / "magi_home.txt"
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(str(home), encoding="utf-8")
        print(f"\nPointed Recap Studio at it with {pointer}")
    print(f"Done: {size / 1e9:.1f} GB in {home}")


if __name__ == "__main__":
    main()
