# Using Recap Studio

## The library

The app opens on the library, **Your recaps**: a card for each project, with its cover, a bar for how far its stages
are and a line saying where it is. **Find a project** narrows them, and **Sort** orders them by when you last worked
on them or by name. A recap that stopped to ask you something is listed first, with **Answer**. Plugins can add
panels under the cards (the Overnight queue's list, Autopilot's next flight).

The rail on the left lists the same projects, each with its line (hover one for its trash icon). **＋ New project** is
at its top, **Open project file…** under the list, the plugins' buttons in an **Automation** section, and **⚙ Settings**
at its foot, with the edition and who writes and voices. In a project, **‹ Library** at the top goes back.

## Projects and the main button

<p align="center">
  <img src="images/project.png" width="100%" alt="A project's Chapters stage: the rail with the library list, the five stages (Chapters, Characters, Script and voice, Video, Publish) each with a tick and its status, the Make the video again button with One step beside it, the chapter table, and the panel at the right with Where they come from, How the pages are read and The scan group's pages">
</p>

<p align="center"><sub>A project's Chapters stage, with Episode 1 of <i>Give My Regards to Black Jack</i> by Shuho Sato, who lets anyone use the series freely (see the README's <a href="../README.md#license-and-credits">credits</a>).</sub></p>

A project opens with its name, a chip for the kind of comic and a **⋯** menu (**Show in folder**, **Save as file…**,
**Remove all chapters**, **Delete project**). Under it is a strip of five stages: **Chapters**, **Characters**,
**Script and voice** (the scenes, their narration and voice), **Video** (the player and the video's files) and
**Publish** (the title and thumbnail, and the posting plugins' buttons). Each says how far it is; click one to open it.
Below the strip, one main button does whatever comes next (**Make the recap**, **Continue the recap**, or **Make the
video again**), with the time it takes beside it. The panel on the right holds the open stage's settings for this
project.

**New project**: click **＋ New project** at the top of the rail (in a project, go back with **‹ Library** first), or
the **＋ New project** card in the library. One page opens, filled in from your last project's answers: the series'
name; what it is (**Webtoon**, **Manga**, **Comic** or **Not sure, tell from the pages**) and the language of its
text; its characters (whether Make the recap finds them, in the first 5 chapters or all, and whether you check the
suggested names or trust them: see [Characters](characters.md)); the narrator's persona (who the narrator is and how
they sound, with **Use the built-in persona** to go back to the app's own; its rules and style are changed later, at
Script and voice → The narrator); and the video (landscape or portrait, size, automatic, pan and zoom or stills, frame
rate and captions, with how long an hour of it takes to make on this computer), with background music, Shorts, a
suggested title and thumbnail (and an AI redraw of it) and YouTube-safe. **What you get**, beside it, sums up your
choices. **Create the project** makes it; **Create it and make the recap now** also starts Make the recap.

<p align="center">
  <img src="images/new-project.png" width="80%" alt="The New project page: the series' name, Webtoon, Manga (picked), Comic or Not sure, the language of its text, how to find the characters, the narrator's persona, and how the video looks, with what you get listed beside it and the buttons Create the project, Create it and make the recap now, and Cancel">
</p>

The video settings are the project's own from then on: its **Video** stage's panel changes them, and its **Characters** stage's panel the characters. (Until 0.1.1 they were app-wide; each project made before keeps the
choices it was made with.) The encoder is the one app-wide video setting (Settings → Video).

There's no advanced mode: everything is in reach where it belongs. **One step**, beside the main button, runs a
single step (Detect panels, Read text, Translate, Characters, Write script, Voice, Check the voice, Enhance pictures, Render video), each with its own
estimate; ticking chapters in the table makes the main button and One step work on just those (the box in the
table's head ticks all or none; Shift+click ticks every chapter from the last one you ticked to it); a chapter's row shows its reorder and voice-over buttons when you hover it; the
finer settings sit under **Details** or **More settings** in each panel and in Settings; and long help text shows
two lines and **More**: click it for the rest (**Less** folds it again).

<p align="center">
  <img src="images/one-step.png" width="60%" alt="One step open beside Make the video again: 1 Detect panels, 2 Read text, 3 Characters, 4 Write script, 5 Voice and 6 Render video, each with what's done and how long redoing it takes">
</p>


1. Create a project (New project, above) and click **Import a folder…** in the Chapters card (the main button says **Add chapters** until there are some, and does the same; **Get chapters from a site…** beside it gets them from a source instead: see [Getting chapters from sites](sources.md)). Pick the series folder; every subfolder (at any depth) that contains images becomes a chapter, and so does every `.cbz`/`.zip` file (and, with the EPUB comics plugin, every `.epub`, split into a volume's chapters). Files that can't be read are listed with why (an EPUB with DRM, say). Review the list, untick anything you don't want, and import.
   - Chapters and pages are sorted naturally (`Chapter 2` before `Chapter 10`, `144.5` after `144`).
   - A chapter is named after its folder. Generic image folders like `pages` or `images` are skipped (`Chapter 3/pages` is named "Chapter 3"), and parent folders are added only when two chapters would otherwise share a name (`Season 1 / Chapter 1`).
   - Images in folders are read where they are, not copied, so keep the source folder in place (re-import if you move it). Pages inside `.cbz`/`.zip` files are extracted into the project.
   - Chapters already in the project are flagged and left unticked, so you can re-import a folder after new chapters come out.
   - **Put them** says where new chapters go: in order by chapter number (the default: each goes after the last chapter whose number isn't above its own, so a late `Chapter 45.5` lands after `Chapter 45`; a name without a number goes at the end), at the start, at the end, or after a chapter you pick. Files dropped onto the window go by number too.
   - You can import while a job runs (a render, say), in this project or another: the job carries on with the chapters it started with.
   - A chapter with the same pages as another (one put in the folder twice, as "34-5" and "34.5") is pointed out once it's imported ("Imported twice?"), so you can delete one before it's narrated twice: pages of the same sizes in the same order, with the first, middle and last nearly the same.
   - You can also drop images, folders or `.cbz`/`.zip` files onto an open project: each archive becomes a chapter, each folder of pictures too (named as Import a folder names them, so a series folder's chapter folders become its chapters), and loose images one chapter. Dropped on the library instead, they open New project, named after what you dropped, and become the new project's chapters once you create it.
2. Click **Make the recap** (later **Continue the recap**): it runs every step on every chapter. Tick the chapters you want to work on (none ticked = all), or run the steps one by one with **One step**. Rename or remove chapters in the Chapters stage (reorder them with the arrows that show when you hover a row).
   - The main button picks up where you left off: it only detects panels in chapters that have none, reads text and writes narration only for panels that don't have them yet, and voices only lines without audio, then renders. It never redoes or overwrites finished work, including narration you edited by hand.
   - A single step that's already partly done asks whether to **Continue** (only what's left) or **Redo all**; one that's fully done asks before redoing.
3. At the Script and voice stage, edit any narration line, untick **In the video** on a scene you don't want, or click **Rewrite this scene** (the panel beside, under **The whole chapter**, has **Rewrite the chapter**). Changing a line clears its audio; **▶ Make the voice for this scene** makes it again.
4. Run **Render video**. It renders the ticked chapters, in order, into the project's `output` folder: named after the project, `Solo Leveling.mp4` for the whole project or `Solo Leveling - Chapter 1 to Chapter 10.mp4` for a range (as its folder is named, so a name with `:` or `?` loses them), each with matching `.srt` subtitles, `.wav` narration and a YouTube chapter list (see [Video](video.md)).

## Scenes

In the Script and voice stage, the strip, the main button and One step step aside: the rail becomes the scene list (**‹** with the project's name goes back, with **Find in the script**, a chip per chapter and **To check**), and the scene chosen is open beside it, with **This scene** in the panel. Reading through, scroll on past the end of the open scene and the next one opens at its top (and up past its top, the one before at its end), so a chapter reads through without a click per scene; the arrow keys walk the list too.

Panel detection cuts webtoon strips finely, at every gap between panels, including gaps crossed by a speech bubble, so it doesn't miss panel boundaries. The pieces of each detected panel start out joined into one **scene**: one narration line, shown in the video as the pieces stacked back together. In the open scene, **split here** (between two of its pieces) makes the piece below start its own scene, and **Join with scene 9** (the number of the scene above) merges it into that one (their narration is combined). Claude regroups the pieces itself when it writes a chapter.

<p align="center">
  <img src="images/script.png" width="100%" alt="The Script and voice stage of a manga project: the scenes down the left, the open scene's pictures beside its narration with a player for its voice line, and the scene's details at the right">
</p>

<p align="center"><sub>The Script and voice stage, with Episode 1 of <i>Give My Regards to Black Jack</i> by Shuho Sato, who lets anyone use the series freely (see the README's <a href="../README.md#license-and-credits">credits</a>).</sub></p>

**Chapter 0 — the opening hook** — is listed first, ahead of Chapter 1's scenes (its row also heads the chapters table: **Open** brings you here). It's the video's spoken opening, drafted by the script writer as a few scenes like a chapter's own, each kept on the project with its own line, voice and panels. A scene's card has the same controls as a chapter scene's: its **Narration** line to edit, its voice to play or **Make the voice for this scene**, and the panels it plays over — **Choose the panels…** picks them in order, else it takes its share of Chapter 1's own scenes so the hook leads straight into them. **New scene**, ↑, ↓ and **Delete scene** shape the list; **Rewrite the hook** has the writer draft all the scenes again (your picked panels are kept), and **In the video** turns the hook off entirely — the video then starts at Chapter 1's title card. Check the voice listens to the hook's lines along with Chapter 1's.

**A piece the wrong way up** — a page scanned sideways or upside down keeps that turn in every piece cut from it, and it shows in the video. The scene list's **Turned pieces** chip scans the pictures: each one's own lettering votes on the quarter-turn it needs (a page's verdict carries to its pieces, so a piece already turned right by hand isn't flagged again), then the list filters to their scenes, each flagged piece tagged with the turn it needs — **⟳ 180°** and the like turn that one piece, and **Turn them upright** turns them all at once. Any piece can also be turned by hand: hover its picture for the **⟳ ⟲** buttons, or open it for the lightbox's **Turn** buttons — the picture turns in place so you see it before the file is saved; black boxes, text boxes and a drawn part all turn with it. (A chapter whose video scrolls down the whole strip doesn't show a piece's own picture — turn its page before Detect panels instead.)

## Settings

- **⚙ Settings** (at the foot of the rail) opens a page beside the rail with the app-wide choices shared by every project, its sections listed on the left: **Script writer** (seven cards: **Claude Code**, **Antigravity**, **Grok**, **Devin Desktop**, **Claude API**, **A cloud service** for OpenRouter, Google Gemini, DeepSeek, Groq or Mistral, and **Ollama, on this PC**, each with its models and keys), **Voice**, **Video** (the encoder, and **Performance**), **Thumbnail redraw**, **Reading comics**, **Sources**, **Projects folder**, **Phone**, **Updates and this PC** and **Look** (the system's light or dark mode, or one of them); then, under Plugins, **Manage plugins** and each plugin's own section. **Find a setting** narrows the list, **Run setup again** at its top reopens the first-run setup, and **Close** (or Escape, or a project in the rail) goes back. They're stored in `data\settings.json`. The rail's foot says who writes and which voice reads.
- **The panel beside a project's stages** holds what differs per series, grouped by stage: at Chapters, the kind of comic, reading direction, the language of its text and how the scan group's pages are found; at Characters, how they're found; at Script and voice, the open scene first (**This scene**), then under **This project** YouTube-safe and **The narrator** (its persona, rules and style, folded); at Video, the video's settings, music and captions; at Publish, the title and thumbnail. A plugin's choice for the project is there on every stage, in a Plugins section.

## Pause and resume

**Pause** (next to Cancel while a job runs) holds the job after the item it's working on: the current panel or line, or for an online writer or a video render the current chapter, which finishes first. **Resume** carries on from exactly that point, so a redo of every chapter doesn't start over. Cancel works while paused.

When writing with Claude or another online service, the job pauses by itself instead of failing, keeping its place:

- **Out of credit**: add credit (for Claude at console.anthropic.com, Settings → Billing; the message names the place for the others), then press Resume. The chapter that hit the limit is sent again; nothing is skipped or handed to the local model.
- **API key rejected or missing**, or no model chosen: fix it in Settings → Script writer (the settings stay open to edit while paused), then Resume.
- **No allowance left on the key's plan** for the model (for example a free key and a bigger model), or **a model the key can't use**: it pauses straight away (waiting wouldn't help), saying so. Choose another model, or check your plan or billing, then Resume. A rate limit that says when to retry is waited out instead.
- **Service busy or unreachable** (rate limit, overloaded, network, or the connection dropping partway through a reply): it waits and tries again on its own, after 30 seconds, 2 minutes and 5 minutes, with a countdown. If it still fails, it pauses so you can Resume later.

A paused job lives in the running app: closing the app ends it. Finished chapters are kept (hover a chapter's **Voice** count or its state in the Chapters table, or look under a scene's narration, to see which model wrote it), so tick the rest and run again.

## Time estimates

Next to the main button, a line says how long what's left takes, for the ticked chapters when some are (hover it for the breakdown by step); **One step** lists each step's own estimate (what's left, and to redo everything), and the Continue / Redo choice shows both. While a job runs, its progress line says about how long is left in the current step (time spent paused doesn't count).

Each estimate is the work a step would do (pages, panels, chapters or scenes, narration lines, video frames) times how fast that work goes. The speeds start from measurements on an RTX 5060 Ti with 12 CPU threads and are replaced by your computer's own as steps finish (blended with what was known, and saved in `data\speeds.json`), per device, script writer and model, and video size, style and encoder. The video's length is worked out from the narration (its audio, or before there's a voice, its length at the voice's pace: about 17.5 characters a second). When the main button will write the script first, chapters without narration are counted as getting a typical amount (about one line per three panels).

## Saving a project as a file

**Save as file…** (in a project's **⋯** menu) writes the whole project into one `.recap` file in its output folder, to keep as a backup or move to another computer. It holds the pages (pages imported from a folder are copied in, so the file doesn't need that folder), panels, script, voice lines, character pictures, the character scan, your recordings and the scenes' subjects. The rendered video, its pieces, the videos for editors and the pictures without text are left out, since the app makes them again. Pictures and sound go in as they are, so the file is about the size of those folders (the 3-chapter test series: 90 MB).

**Open project file…** (in the rail, under the projects), or dropping the `.recap` on the library, opens it as a new project (named "… (2)" next to one of the same name), with everything in its own folder. Files that aren't project files, or that hold anything outside the project's folders, are refused, and a file from a newer version of the app asks for an update.

## Cutting webtoons around speech bubbles

A webtoon strip is cut at its gutters and across the white space inside panels, never through a line of text (see [Limits](#limits)). That still let a cut pass between a bubble's or caption box's outline and its text. The top of the box then ends one scene, and the rest of it, open at the top, starts the next. On 11 test chapters (10 English webtoons, 1 Korean), 467 of 1,885 cuts did that: a quarter.

**Settings → Reading comics → Download the bubble finder** (11.1 MB) fixes that; first-run setup offers it too. It's comic-text-and-bubble-detector by ogkalu, an open model (Apache 2.0) trained on about 11,000 manga, webtoon, manhua and western comic pictures. It finds speech bubbles, the text in them and the text outside them (captions, signs, sound effects). The app uses its small 8-bit version, downloaded into `data\addons\bubbles` (pinned and checksum-checked), not part of the app. With it, **Detect panels** keeps every cut clear of what it finds:

- On the same chapters, 7 cuts went through a bubble's box and none through the text it found. 4 of them run along a row of one colour (the empty edge of a borderless or doubtful bubble, where nothing shows). 3 cut a bubble below its text, in a stretch over 3.3 widths of strip tall with nowhere else to cut: the app cuts through a bubble there rather than make a scene taller than it did before.
- Scenes are fewer and a little bigger (1,896 → 1,443), since the white space beside a bubble isn't cut any more. Where a bubble sits across the whole gutter between two panels, they stay one scene (44 of 1,122 panel breaks).
- It takes about 0.13 s for each width of strip on the CPU (0.2 s for strips 1,000 pixels wide or more): 10 to 40 seconds more per test chapter. The 8-bit model runs no faster on an NVIDIA GPU, so it stays on the CPU.
- Sound effects drawn as part of the art can still be cut through, as before: the model finds lettering, not drawn effects.
- Chapters already cut keep their scenes; it's used for chapters cut from now on. **Detect panels** with **Redo all** cuts a chapter again (its text, script and voice are then made again too). Comic and manga pages are cut at their gutters as before.

Why not a trained panel cutter, as some apps advertise? None exists for webtoon strips. The AI cutters other apps use are YOLO models trained on manga pages, run on whole pages, and anything trained with Ultralytics' YOLO is under the AGPL; the other open panel models (Magi, Koharu) are for non-commercial use only. The strongest open recap tool also cuts webtoon strips by rules, with models marking only the text, bubbles and faces not to cut through, which is what the bubble finder does here.

## Limits

- Panel detection is rule-based, with an optional trained model that keeps a webtoon's cuts out of speech bubbles ([Cutting webtoons around speech bubbles](#cutting-webtoons-around-speech-bubbles)). It handles clean gutters and webtoon strips well. Borderless or overlapping art may come out as one large panel, which the video still pans across.
- A webtoon strip is cut into pieces at its gutters and across the white space inside panels, but not through lettering: a caption's or bubble's lines stay in one piece, so a still never shows half a caption and the text is read whole. On seven test chapters (six English, one Korean) this took the cuts through a line of text from 144 to 33; what's left is mostly sound effects, titles drawn as art and scan sites' watermarks, plus a few lines whose letters touch their bubble's outline. Projects detected with an earlier version keep their pieces until **Detect panels** runs again. Cuts can still go through a bubble between its outline and its text, unless the bubble finder is downloaded (above).
- Text is read in English, and in Korean, Chinese and Japanese with an optional add-on (see [Korean, Chinese and Japanese comics](translation.md)). Comics in other languages aren't read yet.
- Without an NVIDIA GPU, text reading runs on the CPU: expect a couple of seconds per panel; the voice runs on the CPU too (a line takes seconds). Without any GPU encoder (NVIDIA, AMD or Intel), video export runs at roughly half speed.
- Not tried for real: AMD's and Intel's video encoders (no such card here), Resolve's own transitions in Resolve itself, and Groq, Mistral and ElevenLabs with real keys (stand-in servers only).

## Scenes made by Detect panels

In a webtoon chapter, **Detect panels** also puts each conversation (or one moment) in one scene, and leaves out the pieces that are only speech bubbles, a sound effect or nothing. It's done on this computer, with the bubble finder. The pictures left out aren't sent to the script writer; what they say still is, as text. System windows (quests, stats) stay. The script writer sees the pictures and may correct a scene that cuts a conversation. Chapters detected before get it when their script is written, or with Detect panels, as long as nothing is written for them. To turn it off: the Chapters stage's panel, **Webtoons: keep each conversation in one scene and leave out bare speech bubbles**.

On 11 chapters sorted by hand it left out what the hand did on 93 to 98 pieces in 100, and the pictures sent came to 14% fewer tokens.
