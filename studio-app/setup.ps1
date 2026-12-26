# One-time setup: Python environment and packages.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# a step that must work: stop with its error instead of going on (and saying Done) after a failed install
function Step([string]$what) {
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Setup stopped: $what failed (see the error above). Fix that, then run setup again."
        exit 1
    }
}
# the Pythons every package supports: transformers, numpy, scipy and ONNX Runtime need 3.11 or newer,
# rapidocr-onnxruntime older than 3.13
$fits = "import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] < (3, 13)))"

if (Test-Path ".venv\Scripts\python.exe") {
    & .venv\Scripts\python.exe -c $fits *>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "The .venv folder was made with a Python the packages don't support (they need 3.11 or 3.12)."
        Write-Host "Delete the .venv folder, then run this again."
        exit 1
    }
} else {
    Write-Host "Creating Python environment..."
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in "3.12", "3.11") {
            & py -$v -c "exit()" *>$null
            if ($LASTEXITCODE -eq 0) { & py -$v -m venv .venv; break }
        }
    }
    if (-not (Test-Path ".venv\Scripts\python.exe") -and (Get-Command python -ErrorAction SilentlyContinue)) {
        python -c $fits *>$null
        if ($LASTEXITCODE -eq 0) { python -m venv .venv }
    }
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        Write-Host "Recap Studio needs Python 3.11 or 3.12. Install one from https://www.python.org/downloads/"
        Write-Host "(tick 'Add python.exe to PATH'), then run this again."
        exit 1
    }
}
Write-Host "Installing packages..."
& .venv\Scripts\python.exe -m pip install --upgrade pip
Step "Updating pip"
& .venv\Scripts\python.exe -m pip install -r requirements.txt
Step "Installing requirements.txt"
# Chatterbox, the default voice: without its dependency list — its pins fight the app's and
# s3tokenizer's is junk it never imports; requirements.txt has the few they actually need
& .venv\Scripts\python.exe -m pip install --no-deps "chatterbox-tts==0.1.7" "s3tokenizer==0.3.0"
Step "Installing Chatterbox"
# Coqui XTTS isn't a voice any more: an environment set up before keeps its packages (about 1 GB) until now
& .venv\Scripts\python.exe -c "import importlib.util as u, sys; sys.exit(u.find_spec('TTS') is None)"
if ($LASTEXITCODE -eq 0) {
    Write-Host "Removing Coqui XTTS, no longer used..."
    & .venv\Scripts\python.exe -m pip uninstall -y coqui-tts coqui-tts-trainer coqpit-config ko-speech-tools `
        spacy spacy-legacy spacy-loggers thinc sudachipy sudachidict-core
}

# NVIDIA GPU: swap in the GPU build of ONNX Runtime (with its CUDA/cuDNN libraries) so
# text reading runs on the GPU; the app falls back to the CPU if it can't.
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    Write-Host "NVIDIA GPU found; installing GPU support (about 1.3 GB)..."
    & .venv\Scripts\python.exe -m pip install "onnxruntime-gpu[cuda,cudnn]==1.31.0"
    Step "Installing GPU support"
    & .venv\Scripts\python.exe -m pip uninstall -y onnxruntime
    & .venv\Scripts\python.exe -m pip install --force-reinstall --no-deps onnxruntime-gpu==1.31.0
    Step "Installing GPU support"
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "ffmpeg not on PATH; installing a bundled copy..."
    & .venv\Scripts\python.exe -m pip install imageio-ffmpeg
    Step "Installing ffmpeg"
}
# the voice can load: Chatterbox, and the watermarker it needs (resemble-perth goes missing without a word
# when scipy, pyyaml or setuptools' pkg_resources isn't there, and Chatterbox then fails at the first line)
Write-Host "Checking the voice packages..."
& .venv\Scripts\python.exe -c "import perth, chatterbox.mtl_tts; assert perth.PerthImplicitWatermarker, 'resemble-perth''s watermarker is missing'"
Step "Loading Chatterbox"
Write-Host "Done. Start the app with run.bat"
