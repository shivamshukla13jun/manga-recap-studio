<p align="center">
  <img src="docs/images/icon.png" width="96" height="96" alt="Recap Studio's icon: an open book, with lines of text on the left page and a play button on the right">
</p>

<h1 align="center">Recap Studio</h1>

<p align="center">
  <b>Turn comics, manga and webtoons into narrated recap videos, on your own PC.</b>
</p>

<p align="center">
  <a href="https://github.com/iEatNoodlez/RecapStudio/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/iEatNoodlez/RecapStudio?style=flat-square&color=4f6bed"></a>
  <img alt="For Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-4f6bed?style=flat-square">
  <img alt="For Linux" src="https://img.shields.io/badge/Linux-AppImage-4f6bed?style=flat-square">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-4f6bed?style=flat-square"></a>
</p>

<p align="center">
  <a href="https://github.com/iEatNoodlez/RecapStudio/releases/latest"><b>Download</b></a> ·
  <a href="#make-a-recap">Make a recap</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#costs-and-privacy">Costs and privacy</a> ·
  <a href="docs/README.md">Documentation</a>
</p>

<p align="center">
  <img src="docs/images/script.png" width="100%" alt="The Script stage of a manga project: the scenes down the left, the open scene's pictures beside its narration with a player for its voice line, and the scene's details at the right">
</p>

<p align="center"><sub>The Script stage, with Episode 1 of <i>Give My Regards to Black Jack</i> by Shuho Sato: 56 pages became 61 narrated scenes and an 11-minute video. Sato lets anyone use the series freely (see <a href="#license-and-credits">credits</a>).</sub></p>

Add the chapters, press **Make the recap**, and Recap Studio cuts the pages into panels, reads the text, works out who's who, writes the narration, voices it and renders the video, with subtitles, YouTube chapters and a suggested title and thumbnail. No account, credits or watermark.

## Download

For Windows 10 or 11 and for Linux (64-bit), from the [Releases](https://github.com/iEatNoodlez/RecapStudio/releases) page. It comes in two editions, both free:

- **Lite** is the whole app.
- **Full Suite** is Lite with [Recap Studio's plugins](https://github.com/iEatNoodlez/RecapStudio-Plugins#readme) built in: finding the series, what's trending to make a project of, automation, posting to YouTube, branding, passing a site's Cloudflare check yourself in a window, and more languages and file types. Lite can add them one at a time, in Settings → Manage plugins.

| | Windows installer | Windows portable | Linux |
|---|---|---|---|
| Lite | `Recap-Studio-Lite-<version>-setup.exe` | `Recap-Studio-Lite-<version>-portable.zip` | `Recap-Studio-Lite-<version>-x86_64.AppImage` |
| Full Suite | `Recap-Studio-Full-Setup-<version>.exe` | `Recap-Studio-Full-Portable-<version>.zip` | `Recap-Studio-Full-<version>-x86_64.AppImage` |

The installer installs it for everyone on the PC or just for you. Unzip the portable copy anywhere you can write to, on a short path, and run `Recap Studio.exe`. Installing one edition over the other switches between them, and keeps your projects and settings.

On Linux (Ubuntu 22.04, Debian 12, Fedora 36 or newer), make the AppImage executable and start it: see [Linux](docs/linux.md).

**As a server** on a Linux machine you use from a browser (a NAS, a mini PC): [Recap Studio Server](https://github.com/iEatNoodlez/RecapStudio-Cloud) is the same app with no window, behind a login, installed as a service by one script, as a Docker image, or as a package for a QNAP NAS. It runs on 64-bit PCs and on 64-bit ARM (a Raspberry Pi 4 or 5).

Everything it needs is included. The first start downloads the voice model (354 MB) and walks you through a short setup. After that, the app checks for updates when it starts and installs them with one click.

## Make a recap

### 1. Create a project

Press **New project** and fill in one page: the series' name, what kind of comic it is, how to find its characters, how the video looks, and the YouTube options, with what you get summed up beside them. With the Find the series plugin, search for the series instead and it fills the project in for you, and the Trending finder suggests what to recap next.

<p align="center">
  <img src="docs/images/new-project.png" width="80%" alt="The New project page: the series' name, Webtoon, Manga (picked), Comic or Not sure, its language, how to find the characters, the narrator's persona and how the video looks, with what you get listed beside them">
</p>

### 2. Add the chapters and press Make the recap

Press **Import a folder…** and pick the series folder, or get the chapters from a site through a source you bring. Each subfolder of images, and each `.cbz` or `.zip`, becomes a chapter (and each `.epub`, with the EPUB comics plugin). You can also drop files on the window. **Make the recap** then runs every stage on every chapter, and next time it carries on where it stopped. **One step** beside it runs a single step, on the chapters you tick.

### 3. Check who's who

The character scan groups everyone who appears, and your script writer suggests their names from the story. Add them with a click, or let it add its own suggestions without asking.

<p align="center">
  <img src="docs/images/characters.png" width="80%" alt="Characters found: a group of 26 appearances of an older man in glasses, with no name found but the role Director, a description, a box to add him under his role, and buttons to add him, merge him or ignore him">
</p>

<p align="center"><sub>The hospital director appears 26 times but is never named in Episode 1: add him under his role, and the narrator calls him the director until a later chapter gives his name.</sub></p>

### 4. Read the script

The **Script** stage (at the top of this page) lists the scenes down the left and opens one at a time: its pictures, its narration and its voice line. Edit the line, play it, have the scene rewritten, or leave it out of the video.

### 5. Watch the video and take the title

The **Video** stage plays the recap. The project's `output` folder has the video, named after the project (`Solo Leveling.mp4`), with its subtitles, the narration and a YouTube chapter list. **Test render** makes a quick silent copy first, to check the look without waiting for the voices.

<p align="center">
  <img src="docs/images/video.png" width="100%" alt="The Video stage playing the finished recap at 2:30 of 11:13, on a page where Saito introduces himself at the hospital">
</p>

At the **Publish** stage, your script writer also suggests a clickbait title, a few others, and a thumbnail with labels and arrows on the characters, a "?!" and a speech bubble. Change the words or the pictures and it's drawn again, or press **Redraw with AI** to have an image model repaint it. With the Post to YouTube or Post to TikTok plugin, the video goes up from there too.

Below it, **Series trailer** writes two or three spoiler-free trailer scripts (a hook line plus narration beats, each with a picture the writer picked) and renders the one you choose — the title card, the beats' pictures shown in turn with their lines spoken in the video's voice, music under it — saved beside the video as `trailer - <series>.mp4`. And **Search packaging** does one research pass on how the video should be presented: a search-first title, a front-loaded description, tags, the terms people will search, and a thumbnail brief with its reasoning, each applied over the suggestion with a click.

<p align="center">
  <img src="docs/images/thumbnail.jpg" width="80%" alt="A thumbnail of two manga panels side by side: Saito labelled MC with an arrow and a ?!, and the night-shift doctor labelled DRUNK GENIUS with an arrow and the speech bubble SLEEP WHEN YA CAN.">
</p>

<p align="center"><sub>Suggested with the title <i>I Made 2x My Salary in ONE Night… Then They Left Me Alone With a Dying Patient | Manga Recap</i>, and three others to pick from.</sub></p>

## How it works

| Step | What it does | With |
|---|---|---|
| Chapters | Imports folders, .zip and .cbz files, or gets chapters from sites through sources you bring (no scrapers come with the app): search one source or all of them at once, add a plugin list to install everything on it and keep it up to date, and pass a site's Cloudflare check yourself in a window. Checks for new chapters too. | Plugins you add, one at a time or a whole list; gallery-dl or Suwayomi if you run them; the Site check plugin |
| Panels | Cuts the pages into panels. Webtoons are stitched into one strip and cut at the gutters, around the speech bubbles. | OpenCV; ogkalu's comic text-and-bubble detector (optional download) |
| Text | Reads the speech bubbles and captions, in English, Korean, Chinese or Japanese, and can guess who says each line, matched to your characters. | RapidOCR; PaddleOCR's PP-OCRv5 for Korean, Chinese and Japanese (optional download); Magi v2 for speaker guesses (optional download, in the app or as its own install — see tools/magi) |
| Translate | Translates a Korean, Chinese or Japanese comic into English, and can letter the English into the bubbles. | Your script writer |
| Characters | Finds who's who and suggests their names, or takes the cast from AniList or Kitsu. | DeepGHS's detectors and CCIP, the WD tagger (optional download); AniList or Kitsu through the Find the series plugin |
| Script | Writes the narration a chapter at a time, from the pictures and the text. | A local model (Ollama), Claude Code on your Claude plan, Antigravity on your Google AI plan, Grok on your Grok plan, or Claude, Gemini, OpenRouter, DeepSeek, Groq or Mistral with your own key |
| Voice | Reads the narration aloud, or uses your own recording. | Kokoro on your PC, Microsoft Edge's voices, or ElevenLabs |
| Title | Suggests a clickbait title and draws a labelled thumbnail, which an image model can repaint. | Your script writer; Gemini or OpenRouter image models |
| Video | Scrolls webtoons, pans and zooms other comics, crossfades, fills the frame edge-to-edge — cropped, or with the missing sides painted — adds your background music, writes subtitles, can draw CapCut-style captions and cuts Shorts. Panels too tall for the frame can be scrolled, cropped to a chosen part per panel, or cut into frame-high pieces shown one after another. A silent test render checks the look before the real one. | OpenCV and ffmpeg; LaMa for painted sides (optional download) |

**Example Sources:** [RecapStudio-Sources](https://github.com/iEatNoodlez/RecapStudio-Sources) is a list of source plugins for some comic sites. It's kept apart from the app and isn't part of it. To try it, paste its link in Settings → Sources → Plugin lists. Using a source in line with a site's terms is up to you.

## Costs and privacy

Everything runs on your PC unless you choose an online service. A local model with Ollama and the Kokoro voice cost nothing. Online script writers, voices and the thumbnail redraw use your own API key, which is stored only on your PC, and that service bills you; with Claude, a chapter costs about 1¢ to 40¢ depending on the model. Claude Code uses your Claude subscription instead of API credit.

## Good to know

- **Speed**: with an NVIDIA card, text reading and the voice run several times faster (GPU support, a 1.3 GB download, offered in setup). An NVIDIA, AMD or Intel card also speeds up video encoding.
- **Space**: projects are saved in `Recap Studio` in your Documents folder, one folder each. A recap takes several GB.
- **Your phone**: scan a QR code in Settings to check the recaps from a phone on the same Wi-Fi, and run again one that stopped. Only your home network can reach it.
- **YouTube-safe**: for an age-restricted upload of an adult comic, this tones down sex scenes and covers nudity with black boxes. It can make mistakes, so check the video before you upload.
- **Optional add-ons**: the bigger models (Magi's speaker detection, the anime look, the outpainter, the character and box finders) are downloaded on request, never shipped. Magi can also be installed outside the app — [tools/magi](tools/magi/README.md) or `python -m recap.magi install --dir D:\magi` — so it survives reinstalls and the app never deletes it.

## Documentation

The [docs](docs/README.md) cover every feature in detail:

- [Install, files and updates](docs/install.md)
- [Linux](docs/linux.md)
- [Using Recap Studio](docs/using.md)
- [Script writers and the prompt](docs/script-writers.md)
- [Korean, Chinese and Japanese comics](docs/translation.md)
- [Characters](docs/characters.md)
- [Voice](docs/voice.md)
- [Video](docs/video.md)
- [YouTube title, thumbnail and YouTube-safe](docs/youtube.md)
- [Your phone](docs/phone.md)
- [Plugins](docs/plugins.md)
- [Getting chapters from sites](docs/sources.md)
- [The scan group's pages](docs/scan-group-pages.md)
- [Performance and the GPU](docs/performance.md)

## Run from source

With Python 3.10, 3.11 or 3.12 installed, double-click `setup.bat` (it runs `studio-app\setup.ps1` for you), or from a terminal:

```powershell
cd studio-app
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Then double-click `run.bat` to start the app. Building the installer is covered in [Install, files and updates](docs/install.md#building-the-installer). On Linux, with Python 3.12 or newer: `cd studio-app`, `./setup.sh`, then `./run.sh` ([Linux](docs/linux.md#running-from-source)).

## License and credits

MIT. The models it downloads have their own licenses, listed where the app offers them. Magi is for non-commercial use only.

The screenshots show Episode 1 of *Give My Regards to Black Jack* (ブラックジャックによろしく) by Shuho Sato, from Denshobato's English edition. Sato lets anyone copy, adapt and publish the series, commercially or not, without asking ([his report on the terms](https://note.com/shuho_sato/n/neda36a41a7b3), in Japanese). The narration, voice, title and thumbnail in them were made by Recap Studio, with Claude Code writing.
