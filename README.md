<p align="center">
  <img src="studio-app/docs/images/icon.png" width="96" height="96" alt="Manga Recap Studio's icon: an open book, with lines of text on the left page and a play button on the right">
</p>

<h1 align="center">Manga Recap Studio</h1>

<p align="center">
  A checked voice, finer control over pieces, backdrops and characters, and fixes for scenes whose first pieces are left out.
</p>

<p align="center">
  <b>Turn comics, manga and webtoons into narrated recap videos, on your own PC.</b>
</p>

<p align="center">
  <a href="https://github.com/shivamshukla13jun/manga-recap-studio/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/shivamshukla13jun/manga-recap-studio?style=flat-square&color=4f6bed"></a>
  <img alt="For Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-4f6bed?style=flat-square">
  <img alt="For Linux" src="https://img.shields.io/badge/Linux-AppImage-4f6bed?style=flat-square">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-4f6bed?style=flat-square"></a>
</p>

<p align="center">
  <a href="https://github.com/shivamshukla13jun/manga-recap-studio/releases/latest"><b>Download</b></a> ·
  <a href="#make-a-recap">Make a recap</a> ·
  <a href="#whats-new">What's new</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#costs-and-privacy">Costs and privacy</a> ·
  <a href="studio-app/docs/README.md">Documentation</a>
</p>

<p align="center">
  <img src="studio-app/docs/images/script.png" width="100%" alt="The Script stage of a manga project: the scenes down the left, the open scene's pictures beside its narration with a player for its voice line, and the scene's details at the right">
</p>

<p align="center"><sub>The Script stage, with Episode 1 of <i>Give My Regards to Black Jack</i> by Shuho Sato: 56 pages became 61 narrated scenes and an 11-minute video. Sato lets anyone use the series freely (see <a href="#license-and-credits">credits</a>).</sub></p>

Add the chapters, press **Make the recap**, and Manga Recap Studio cuts the pages into panels, reads the text, works out who's who, writes the narration, voices it and renders the video, with subtitles, YouTube chapters and a suggested title and thumbnail. No account, credits or watermark.

## What's new

- **Check the voice**: a pipeline step after Voice that listens to every voiced line with a speech recognizer (English and Hindi models), cuts sound that isn't in the script (leftover mumbling, long trailing silence), makes the line again when it doesn't match, marks takes that still need a listen, and re-renders the chapter when anything changed. Recordings you made are never touched; chapter 0's hook scenes are listened to along with chapter 1's lines.
- **Chatterbox is the only local voice** (Coqui XTTS removed): voice-clone samples are kept in `voices/` outside the app so a fresh copy reuses them; long lines are read in chunks with real pauses; speed-up keeps the voice's character instead of a metallic sound; it's tuned for natural Hindi (words like *wah*, *yah* pronounced the Mumbai way).
- **Backdrops**: the video's sides can be filled sharp or blurred, or with a video file you pick, at the brightness you want. Your project's video settings can be made the default for every new project.
- **Erase the text**: draw a box over a speech bubble or caption on a panel and the text inside is painted out with the bubble's own colour — with an Undo the erase button, and the original kept in `replaced/`.
- **Editable "the pictures say"**: the scene's OCR text is a text box — fix the reader's mistakes there and the script writer is sent your version.
- **Characters, checked first**: the found-characters review ticks each appearance, so a bad look-a-like picture is never added to a character; the done list folds away into one line of small pictures so the card you're reviewing keeps its size.
- **Delete ticked chapters** and **copy chapters between projects**, from the chapters list.
- **Left-out pieces fixed**: scenes whose first piece is left out still get a script (their text is sent too), the script page shows them, and leaving a piece out no longer loses the script, voice or crops on it.
- **Per-panel picks for tall panels** and a scene-by-scene webtoon mode (`webtoon_video`), saved with the video settings.

## Download

For Windows 10 or 11 and for Linux (64-bit), from the [Releases](https://github.com/shivamshukla13jun/manga-recap-studio/releases) page. It comes in two editions, both free:

- **Lite** is the whole app.
- **Full Suite** is Lite with [the plugins](https://github.com/shivamshukla13jun/maga-recap-plugins#readme) built in: finding the series, what's trending to make a project of, automation, posting to YouTube, branding, passing a site's Cloudflare check yourself in a window, and more languages and file types. Lite can add them one at a time, in Settings → Manage plugins.

| | Windows installer | Windows portable | Linux |
|---|---|---|---|
| Lite | `Recap-Studio-Lite-<version>-setup.exe` | `Recap-Studio-Lite-<version>-portable.zip` | `Recap-Studio-Lite-<version>-x86_64.AppImage` |
| Full Suite | `Recap-Studio-Full-Setup-<version>.exe` | `Recap-Studio-Full-Portable-<version>.zip` | `Recap-Studio-Full-<version>-x86_64.AppImage` |

The installer installs it for everyone on the PC or just for you. Unzip the portable copy anywhere you can write to, on a short path, and run `Recap Studio.exe`. Installing one edition over the other switches between them, and keeps your projects and settings.

On Linux (Ubuntu 22.04, Debian 12, Fedora 36 or newer), make the AppImage executable and start it: see [Linux](studio-app/docs/linux.md).

**As a server** on a Linux machine you use from a browser (a NAS, a mini PC): `./run.sh --server` runs the same app with no window, behind a login: see [Linux](studio-app/docs/linux.md).

Everything it needs is included. The first start walks you through a short setup (the default voice's model, about 1.5 GB, downloads inside the app on first use). After that, the app checks for updates when it starts and installs them with one click.

## Make a recap

### 1. Create a project

Press **New project** and fill in one page: the series' name, what kind of comic it is, how to find its characters, how the video looks, and the YouTube options, with what you get summed up beside them. With the Find the series plugin, search for the series instead and it fills the project in for you, and the Trending finder suggests what to recap next.

<p align="center">
  <img src="studio-app/docs/images/new-project.png" width="80%" alt="The New project page: the series' name, Webtoon, Manga (picked), Comic or Not sure, its language, how to find the characters, the narrator's persona and how the video looks, with what you get listed beside them">
</p>

### 2. Add the chapters and press Make the recap

Press **Import a folder…** and pick the series folder, or get the chapters from a site through a source you bring. Each subfolder of images, and each `.cbz` or `.zip`, becomes a chapter (and each `.epub`, with the EPUB comics plugin). You can also drop files on the window. **Make the recap** then runs every stage on every chapter, and next time it carries on where it stopped. **One step** beside it runs a single step, on the chapters you tick.

### 3. Check who's who

The character scan groups everyone who appears, and your script writer suggests their names from the story. Add them with a click, or let it add its own suggestions without asking.

<p align="center">
  <img src="studio-app/docs/images/characters.png" width="80%" alt="Characters found: a group of 26 appearances of an older man in glasses, with no name found but the role Director, a description, a box to add him under his role, and buttons to add him, merge him or ignore him">
</p>

<p align="center"><sub>The hospital director appears 26 times but is never named in Episode 1: add him under his role, and the narrator calls him the director until a later chapter gives his name.</sub></p>

### 4. Read the script

The **Script** stage (at the top of this page) lists the scenes down the left and opens one at a time: its pictures, its narration and its voice line. Edit the line, play it, have the scene rewritten, or leave it out of the video.

### 5. Watch the video and take the title

The **Video** stage plays the recap. The project's `output` folder has the video, named after the project (`Solo Leveling.mp4`), with its subtitles, the narration and a YouTube chapter list. **Test render** makes a quick silent copy first, to check the look without waiting for the voices.

<p align="center">
  <img src="studio-app/docs/images/video.png" width="100%" alt="The Video stage playing the finished recap at 2:30 of 11:13, on a page where Saito introduces himself at the hospital">
</p>

At the **Publish** stage, your script writer also suggests a clickbait title, a few others, and a thumbnail with labels and arrows on the characters, a "?!" and a speech bubble. Change the words or the pictures and it's drawn again, or press **Redraw with AI** to have an image model repaint it, or use a picture of your own. The chapters the video covers go on the thumbnail (CHAPTER 1-59), with a few words of yours if you like (SEASON 1 EXPLAINED). The title, description and tags are researched from the whole story and what people search YouTube for, and the writer then edits its own draft. With the Post to YouTube or Post to TikTok plugin, the video goes up from there too.

The video itself opens with a spoken hook: a few scenes' tease of the series, written once by the writer in the narration's language and played as chapter 1's own opening, ahead of its title card. It's kept as **Chapter 0**: the first row of the chapters table opens it in the script's scene editor, where each scene's line can be edited, voiced again and given its own panels, and scenes added, moved or dropped like a chapter's own. And **Search packaging** does one research pass on how the video should be presented: a search-first title, a front-loaded description, tags, the terms people will search, and a thumbnail brief with its reasoning, each applied over the suggestion with a click.

<p align="center">
  <img src="studio-app/docs/images/thumbnail.jpg" width="80%" alt="A thumbnail of two manga panels side by side: Saito labelled MC with an arrow and a ?!, and the night-shift doctor labelled DRUNK GENIUS with an arrow and the speech bubble SLEEP WHEN YA CAN.">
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
| Voice | Reads the narration aloud, or uses your own recording. | Chatterbox on your PC, Microsoft Edge's voices, or ElevenLabs |
| Voice check | Listens to every voiced line, cuts sound that isn't in the script, voices a bad take again and re-renders what changed. | Vosk speech recognizer (English and Hindi models) |
| Title | Suggests a clickbait title and draws a labelled thumbnail, which an image model can repaint. | Your script writer; Gemini or OpenRouter image models |
| Video | Scrolls webtoons, pans and zooms other comics, crossfades, fills the frame edge-to-edge — cropped, or with the missing sides painted — adds your background music, writes subtitles, can draw CapCut-style captions and cuts Shorts. Panels too tall for the frame can be scrolled, cropped to a chosen part per panel, or cut into frame-high pieces shown one after another. A silent test render checks the look before the real one. | OpenCV and ffmpeg; LaMa for painted sides (optional download) |

**Example Sources:** [maga-recap-plugins-sources](https://github.com/shivamshukla13jun/maga-recap-plugins-sources) is a list of source plugins for some comic sites. It's kept apart from the app and isn't part of it. To try it, paste its link in Settings → Sources → Plugin lists. Using a source in line with a site's terms is up to you.

## Costs and privacy

Everything runs on your PC unless you choose an online service. A local model with Ollama and a voice on your PC cost nothing. Online script writers, voices and the thumbnail redraw use your own API key, which is stored only on your PC, and that service bills you; with Claude, a chapter costs about 1¢ to 40¢ depending on the model. Claude Code uses your Claude subscription instead of API credit.

## Good to know

- **Speed**: with an NVIDIA card, text reading runs several times faster (GPU support, a 1.3 GB download, offered in setup). An NVIDIA, AMD or Intel card also speeds up video encoding.
- **Space**: projects are saved in `Recap Studio` in your Documents folder, one folder each. A recap takes several GB.
- **Your phone**: scan a QR code in Settings to check the recaps from a phone on the same Wi-Fi, and run again one that stopped. Only your home network can reach it.
- **YouTube-safe**: for an age-restricted upload of an adult comic, this tones down sex scenes and covers nudity with black boxes. It can make mistakes, so check the video before you upload.
- **Optional add-ons**: the bigger models (Magi's speaker detection, the anime look, the outpainter, the character and box finders) are downloaded on request, never shipped. Magi can also be installed outside the app — [tools/magi](studio-app/tools/magi/README.md)

## Documentation

The [docs](studio-app/docs/README.md) cover every feature in detail:

- [Install, files and updates](studio-app/docs/install.md)
- [Linux](studio-app/docs/linux.md)
- [Using Manga Recap Studio](studio-app/docs/using.md)
- [Script writers and the prompt](studio-app/docs/script-writers.md)
- [Korean, Chinese and Japanese comics](studio-app/docs/translation.md)
- [Characters](studio-app/docs/characters.md)
- [Voice](studio-app/docs/voice.md)
- [Video](studio-app/docs/video.md)
- [YouTube title, thumbnail and YouTube-safe](studio-app/docs/youtube.md)
- [Your phone](studio-app/docs/phone.md)
- [Plugins](studio-app/docs/plugins.md)
- [Getting chapters from sites](studio-app/docs/sources.md)
- [The scan group's pages](studio-app/docs/scan-group-pages.md)
- [Performance and the GPU](studio-app/docs/performance.md)

## Run from source

With Python 3.11 or 3.12 installed, double-click `setup.bat` (it runs `studio-app\setup.ps1` for you), or from a terminal:

```powershell
cd studio-app
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Then double-click `run.bat` to start the app. Building the installer is covered in [Install, files and updates](studio-app/docs/install.md#building-the-installer). On Linux, with Python 3.12: `cd studio-app`, `./setup.sh`, then `./run.sh` ([Linux](studio-app/docs/linux.md#running-from-source)).

## License and credits

[MIT](studio-app/LICENSE). The models it downloads have their own licenses, listed where the app offers them. Magi is for non-commercial use only.

The screenshots show Episode 1 of *Give My Regards to Black Jack* (ブラックジャックによろしく) by Shuho Sato, from Denshobato's English edition. Sato lets anyone copy, adapt and publish the series, commercially or not, without asking ([his report on the terms](https://note.com/shuho_sato/n/neda36a41a7b3), in Japanese). The narration, voice, title and thumbnail in them were made by Manga Recap Studio, with Claude Code writing.
