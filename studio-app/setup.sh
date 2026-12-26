#!/usr/bin/env bash
# One-time setup on Linux, from source: the Python environment and the packages (with Qt for the window).
# Needs Python 3.12, with its venv module (Ubuntu and Debian: python3.12-venv): rapidocr-onnxruntime isn't built
# for 3.13 or newer.
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  command -v python3.12 >/dev/null 2>&1 && PY=python3.12 || PY=python3
fi
FITS='import sys; sys.exit(sys.version_info[:2] != (3, 12))'
if ! "$PY" -c "$FITS" 2>/dev/null; then
  echo "Recap Studio needs Python 3.12, and $PY isn't. Install python3.12 (with python3.12-venv on Ubuntu"
  echo "and Debian), or run this again with PYTHON=/path/to/python3.12 ./setup.sh"
  exit 1
fi
if [ -x .venv/bin/python ] && ! .venv/bin/python -c "$FITS" 2>/dev/null; then
  echo "The .venv folder was made with a Python the packages don't support (they need 3.12)."
  echo "Delete the .venv folder, then run this again."
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Creating Python environment..."
  "$PY" -m venv .venv
fi
echo "Installing packages..."
.venv/bin/python -m pip install --upgrade pip
# the window: Qt's web view (Chromium, like Windows' Edge window), all from pip
.venv/bin/python -m pip install -r requirements.txt "pywebview[qt]"
# Chatterbox, the default voice: without its dependency list — its pins fight the app's and
# s3tokenizer's is junk it never imports; requirements.txt has the few they actually need
.venv/bin/python -m pip install --no-deps "chatterbox-tts==0.1.7" "s3tokenizer==0.3.0"
# Coqui XTTS isn't a voice any more: an environment set up before keeps its packages (about 1 GB) until now
if .venv/bin/python -c "import importlib.util as u, sys; sys.exit(u.find_spec('TTS') is None)"; then
  echo "Removing Coqui XTTS, no longer used..."
  .venv/bin/python -m pip uninstall -y coqui-tts coqui-tts-trainer coqpit-config ko-speech-tools spacy spacy-legacy spacy-loggers thinc sudachipy sudachidict-core
fi

# NVIDIA GPU: swap in the GPU build of ONNX Runtime (with its CUDA/cuDNN libraries) so text reading
# runs on the GPU; the app falls back to the CPU if it can't.
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  echo "NVIDIA GPU found; installing GPU support (about 1.6 GB)..."
  .venv/bin/python -m pip install "onnxruntime-gpu[cuda,cudnn]==1.31.0"
  .venv/bin/python -m pip uninstall -y onnxruntime
  .venv/bin/python -m pip install --force-reinstall --no-deps onnxruntime-gpu==1.31.0
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg isn't installed; installing a bundled copy (it can't use the graphics card to encode). Your"
  echo "distribution's ffmpeg is better: sudo apt install ffmpeg (Ubuntu, Debian), or from RPM Fusion on Fedora."
  .venv/bin/python -m pip install imageio-ffmpeg
fi
# the voice can load: Chatterbox, and the watermarker it needs (resemble-perth goes missing without a word when
# scipy, pyyaml or setuptools' pkg_resources isn't there, and Chatterbox then fails at the first line)
echo "Checking the voice packages..."
.venv/bin/python -c "import perth, chatterbox.mtl_tts; assert perth.PerthImplicitWatermarker, \"resemble-perth's watermarker is missing\""
echo "Done. Start the app with ./run.sh"
