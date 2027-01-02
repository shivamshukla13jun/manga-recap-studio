# Install, files and updates

## Download and install

Download from the [Releases](https://github.com/shivamshukla13jun/manga-recap-studio/releases) page (Windows 10 or 11, 64-bit). There are two editions, both free, from the same version of the app:

- **Lite**: the whole app, with no plugins. You can install single plugins in Settings → **Manage plugins**.
- **Full Suite**: Lite with the [plugins](plugins.md) that add features built in, in the app's own `plugins\` folder.

| | Installer | Portable |
|---|---|---|
| Lite | `Recap-Studio-Lite-<version>-setup.exe` | `Recap-Studio-Lite-<version>-portable.zip` |
| Full Suite | `Recap-Studio-Full-Setup-<version>.exe` | `Recap-Studio-Full-Portable-<version>.zip` |

The two share their folders and data: installing Full Suite over Lite (or Lite over Full Suite) switches edition and keeps every project and setting. Lite installed over Full Suite takes out the plugins Full Suite came with; plugins you installed from the list stay. Each copy updates to its own edition, and copies of 0.1.x update to Lite. The window's title, the foot of the rail (under **⚙ Settings**) and Settings → Updates and this PC say which edition and version you have.

- **The installer**: installs into `C:\Program Files\Recap Studio` for everyone on the PC (Windows asks for admin rights, and again for each update), or, if you pick **Install for me only** at the start, into `%LOCALAPPDATA%\Programs\Recap Studio` without them. It adds a Start menu shortcut (and a desktop one if you tick it). Installing a newer version over it keeps the way it was installed, and your projects and settings.
- **The portable zip**: unzip it anywhere you can write to (not Program Files) whose path is under about 90 characters (Windows' 260-character limit on file paths, with the app's deepest files and room to unpack an update), and run `Recap Studio.exe`.

Both carry their own Python with every package, so there's nothing else to install. The default voice, Chatterbox, downloads its model (about 1.5 GB) inside the app the first time it's used. Where your files go (uninstalling and updating leave all of them):

- **Projects**: one folder per project, named after it, in `Documents\Recap Studio`. **Settings → Projects folder** moves them anywhere (another drive, say), and **⋯ → Show in folder** opens a project's folder. First-run setup shows the folder, and warns when OneDrive or another cloud service syncs it: a recap runs to several GB.
- **Settings, API keys and logs**: `%APPDATA%\Recap Studio`.
- **The add-ons** (GPU support among them): `%LOCALAPPDATA%\Recap Studio` (gigabytes, so kept out of roaming profiles).
- **The portable copy** keeps all of it next to itself instead: `data` (with `data\projects`).

Copies installed by 0.1.0 kept everything next to the app; the first start after updating moves it to these places. The window uses WebView2, which comes with Windows 11 and current Windows 10. The packaged app carries the CPU build of ONNX Runtime, the engine text reading runs on; with an NVIDIA card, **GPU support** (offered in first-run setup and Settings → Video → Performance) downloads the GPU build, 1.3 GB, so it runs on the card instead (see [GPU](performance.md#gpu)).

**Updates**: once per start the app asks GitHub whether a newer release is out (one request to GitHub's API, with nothing about you in it; Settings → Updates and this PC turns it off, or checks now). When there is one, **⬆ Update to x.y.z** appears at the foot of the rail, above **⚙ Settings**. It shows what's new, then **Update now** downloads the release's file, checks it against the SHA-256 GitHub lists for it, closes the app, installs it and opens it again: an installed copy runs the new setup, and a portable copy swaps in the new program files, putting the old ones back if anything goes wrong. Your projects, settings and models are never touched. It waits while a job is running. **Skip this version** hides the button until the next release. A copy run from source isn't checked: `git pull` updates it.

## First-run setup

The first time the app opens, a short setup walks through everything you'd otherwise look for in Settings, saving each choice as you make it:

1. **Welcome to Recap Studio**: where your projects are saved (with **Change…**), and what this computer has: whether the voice is ready, ffmpeg, an NVIDIA GPU and a GPU video encoder (NVIDIA, AMD or Intel) are there. With Chatterbox, the default voice, its package can be installed there when it's missing (about 45 MB from PyPI), and its model downloaded (about 1.5 GB from Resemble AI on Hugging Face); the online voices need nothing. The installed app reads text on the CPU even with an NVIDIA card (it carries the CPU build of ONNX Runtime); the card still encodes the videos, and setup says which is which. With a card, the CPU line has a **Download GPU support** button (1.3 GB, see [GPU](performance.md#gpu)), with Cancel; it's used from the next start.
2. **Script writer**: Claude, Claude Code (your Claude plan, with its sign-in), Antigravity (your Google AI plan, with agy's sign-in), Grok (your Grok plan, with grok's sign-in), Devin Desktop (your Devin plan, with devin's sign-in), OpenRouter, Google Gemini, DeepSeek, Groq, Mistral or a local model, with the API key and model for the one you pick (or how to install Ollama).
3. **Voice**: pick a voice and speed, and play a sample.
4. **Video encoding**: the GPU's encoder or the CPU, with how long an hour of 1080p video takes on this computer. How each video looks is chosen per project, when it's created.
5. **Optional downloads**: the English text-reading model (ticked; 9 MB), the bubble finder (ticked; 11.1 MB), the character scan models (586 MB) and Magi (4.9 GB, after agreeing to its license). They download in the background once you press **Next (start the downloads)**.
6. A summary.

**Skip setup** closes it for good; **Settings → Run setup again** brings it back any time.

## Where things live

`recap\paths.py` decides: an installed copy uses Windows' places (see [Download and install](#download-and-install)), a portable copy or one run from source keeps everything next to itself, as listed here (`RECAP_DATA` points it all at another folder, for testing). A project is found by the id saved first in its `project.json`, so its folder can be renamed or moved by hand while the app is closed.

- `data\projects\<project name>\` (or the projects folder chosen in Settings) holds `project.json`, `pages\`, `panels\`, `audio\`, `output\`, `characters\` (character pictures), `render\` (each chapter's finished video piece, reused by the next render; safe to delete, at the cost of rendering everything again), `editors\` (each chapter's video for **Export for editors** → Any editor, reused the same way), `textless\` (the pictures without their text, reused the same way), `voiceover\` (your recordings) and `focus.json` (each scene's subject).
- `data\settings.json` holds the app-wide settings, `data\speeds.json` the speeds learned for time estimates, and `data\*_key.txt` the API keys (the script writers' and ElevenLabs'). `data\plugins\` holds the source plugins you added (each with the log of what it printed) and, each in a folder of its own, the plugins installed from Recap Studio's plugin list (`features.json` says which are switched off); `data\plugin-data\` holds those plugins' own files, and `data\suwayomi_login.json` the Suwayomi server's login, when it has one. The app's own `plugins\` folder holds the plugins an edition comes with.
- `data\addons\magi\`, `data\addons\charscan\`, `data\addons\ocr_en\`, `data\addons\focus\`, `data\addons\boxes\`, `data\addons\bubbles\`, `data\addons\vosk\` and `data\addons\gpu\` hold the Magi add-on, the character scan models, the English text model, the subject finder, the box finder, the bubble finder, the speech recognizer and GPU support when downloaded; each project's `scan\` holds the last scan's snapshots.
- `recap\` holds the code: `importer.py` (folder scan and chapter import), `sources.py` and `plugin_host.py` (getting chapters from sites: plugins, gallery-dl and Suwayomi), `plugins.py` (plugins that add features, from Recap Studio's own list), `panels.py` and `bubbles.py` (cutting pages and webtoon strips, and the bubble finder), `ocr.py`, `script.py`, `claude.py` and `cloud.py` (the online script writers), `tts.py` and `online_voices.py` (the voices), `voiceover.py` (your own recording), `video.py`, `focus.py` (the scenes' subjects), `textless.py` (the pictures without text), `cover.py` (black boxes and the box finder), `editors.py` (export for video editors), `package.py` (project files), `credits.py` (the scan group's pages), `estimates.py` (time estimates), `magi.py` and `magi_worker.py` (the Magi add-on), `charscan.py` (character scan), `gpu.py` (the NVIDIA GPU, and GPU support), `pipeline.py` (steps and the background worker), `server.py` (local API, 127.0.0.1 only) and `web\` (the interface).

## Run from source

### Setup (once)

Needs Python 3.11 or 3.12. For the free local script writer, also Ollama with at least one model pulled (for example `ollama pull gemma3`); the online writers only need an API key.

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

This creates `.venv` and installs the packages — Chatterbox, the default voice, comes with them (its pinned packages fight the app's, so setup adds it without its dependency list). In an installed copy it's a download at first-run setup instead (about 45 MB); its model downloads inside the app on first use either way.

### Run

Double-click `run.bat`. It opens a desktop window (WebView2, the same engine RecapSynth uses).

The tests: `.venv\Scripts\python tests\run.py` (each on a scratch data folder with made-up projects; see `tests\README.md`).

To use your normal browser instead:

```powershell
.venv\Scripts\python -m recap --browser
```

### Building the installer

`packaging\build.ps1 -Version 1.0.0 -Edition lite` builds `dist\Recap Studio\` (the app with its own Python from [python-build-standalone](https://github.com/astral-sh/python-build-standalone), the packages in `requirements.txt` plus imageio-ffmpeg, and `Recap Studio.exe`, a small launcher compiled from `packaging\launcher`), zips it as the portable download, and, when [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed, compiles `packaging\installer.iss` into the setup. `-Edition full` builds Full Suite: the same, with the feature plugins from Recap Studio's plugin list unpacked into the app's `plugins\` folder (`packaging\bundle_plugins.py`, each checked against the list's SHA-256), at the list's commit that `packaging\plugins.json` pins. Before tagging a release, move that pin to the list's latest commit once the list's tests pass against this version, and tag that commit of the list `app-v<version>`. `-PluginsFrom <a checkout of the list>` takes them from there instead (testing). Both write `VERSION` and `EDITION` into the app's folder.

Pushing a tag such as `v1.0.0` to GitHub builds both editions in GitHub Actions (`.github\workflows\build.yml`) and attaches the four files to a release, with `packaging\release-notes.md` (which file is which) above GitHub's list of changes; running that workflow by hand keeps them as the run's artifacts instead. The app's update check (`recap/updates.py`) reads the latest release of `shivamshukla13jun/manga-recap-studio` and picks its edition's file by name: Lite's end in `-setup.exe` (installed copies) and `-portable.zip` (portable ones), which is what copies of 0.1.x look for too, and Full Suite's are `Recap-Studio-Full-Setup-<version>.exe` and `Recap-Studio-Full-Portable-<version>.zip`, which they don't match. So keep those names. Tags are versions (`v1.2.0`, or `v1.3.0-beta.1` for a pre-release, which GitHub's "latest" leaves out).

## Shipping the app

The app is shipped without models. Ollama models come from Ollama, and Chatterbox's voice model, Magi, the character scan models, the English text model, the subject finder, the box finder, the bubble finder, the speech recognizer and GPU support are downloaded from inside the app. When packaging, leave out `data\` (projects, settings, API keys, learned speeds, add-ons) and `.venv\`. A fresh install then opens with the first-run setup.
