# Magi for Recap Studio — a standalone install

Magi v2 guesses who says each line in a comic (speaker detection), matching people to the
character pictures you give it. Recap Studio offers it as an add-on in Settings → Reading comics.
This folder installs it **outside the app instead**: its own Python environment and model cache
in a folder you choose, kept entirely apart from Recap Studio's `data` — so the app can never
delete it, and it survives reinstalls, moves and failed app-side downloads.

## Install

```powershell
tools\magi\install.bat                  # into a "magi" folder next to the Recap Studio folder
tools\magi\install.bat --dir D:\magi    # anywhere you like
tools\magi\install.bat --device cuda    # NVIDIA PyTorch build (default is CPU)
```

Linux: `./tools/magi/install.sh` with the same options. Any Python 3.11+ on PATH works; the
environment it creates (`<dir>\env`) is self-contained. The downloads are about 1.3 GB (CPU)
or 3 GB (NVIDIA) of PyTorch plus ~2 GB of models.

The same thing from inside the app's checkout, using the app's own installer code:

```powershell
.venv\Scripts\python.exe -m recap.magi install --dir D:\magi --yes
.venv\Scripts\python.exe -m recap.magi status
.venv\Scripts\python.exe -m recap.magi remove
```

## How the app finds it

The installer writes one line — the folder path — into `data\addons\magi_home.txt`. Recap Studio
checks (in order): the `MAGI_DIR` environment variable, that note, then its own `data\addons\magi`
add-on folder. So an outside copy wins; remove the note (or press "Stop using this copy" in
Settings → Reading comics) and the app forgets it — the folder itself is never touched.

## License

Magi v2 is by Ragav Sachdeva, Gyungin Shin and Andrew Zisserman (University of Oxford), for
personal, research, non-commercial and not-for-profit use only
(<https://huggingface.co/ragavsachdeva/magiv2>). By installing it you agree to that.
