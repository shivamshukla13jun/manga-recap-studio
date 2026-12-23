# Characters

## Scan for characters

**Characters → Find characters…** finds the characters in your chapters, groups each one's appearances and suggests what they look like, so you can fill in the character list without typing it all yourself.

<p align="center">
  <img src="images/characters-stage.png" width="100%" alt="The Characters stage: Find characters…, Review scan (1 to go) and + Add character above Eijiro Saito's card, with his gender, other names, description and four pictures of him; the panel at the right has Finding them: find the characters before the script, scan the first 5 chapters it writes, trust the suggested names">
</p>

<p align="center"><sub>The Characters stage, with Episode 1 of <i>Give My Regards to Black Jack</i> by Shuho Sato, who lets anyone use the series freely (see the README's <a href="../README.md#license-and-credits">credits</a>).</sub></p>

Once the scan models are installed, **One step ▾** also lists **Characters**, after Read text (and Translate, for a raw). It opens the scan, or the review when groups are still waiting for names.

The main button finds the characters too, before the script, so the narrator knows who is who. In a project that's never been scanned and has no named characters, it scans the first five chapters it's about to write and suggests names with your script writer, then pauses with the review open. Add or ignore each character and the script is written straight after; **Resume** writes it without them. **Suggest names** and **Scan again…** work while it waits: the paused job does them and goes on waiting. When it's paused for something else (Claude Code isn't logged in, say), either one offers to stop that job first; nothing is lost, and pressing the main button again carries on from where it stopped. It pauses like this once per scan, also for groups left from a scan you started yourself (to scan more chapters, use **Scan again…**). Each project chooses (New project, or the Characters stage's panel): whether the main button looks for the characters at all, whether it scans the first 5 chapters it writes or all of them, and whether it waits for you to check the names or **trusts** them. Trusting adds the suggestions as **Add all suggested** does (extras ignored, groups without a name left for the review) and writes the script straight away, so look the **Characters** stage over afterwards. Write script on its own reminds you instead when the character list is empty or scanned groups are unnamed, with **Write anyway**, which isn't asked again for that project until that changes. Without the scan models, **One step ▾** has no Characters step, and the main button's job notes that characters weren't looked for.

- The first time, it offers to download its models (about 586 MB into `data\addons\charscan`, not part of the app): DeepGHS's anime person and head detectors (MIT) and CCIP (OpenRAIL), and SmilingWolf's WD tagger v3 (Apache 2.0). All allow commercial use. Each file is pinned to a version and checked against its checksum. Settings → Reading comics can remove them.
- Pick the chapters: the ticked ones, the first five, or all. It runs as a normal job (Pause and Cancel work) at roughly 0.05 s per panel on a GPU; Chapters 1–3 of a webtoon (320 panels) took about 20 seconds.
- Each group shows its clearest views (not explicit ones, when there are any), how often it appears, suggested traits (hair colour and style, eye colour, glasses, accessories, clothing) and a description built from them. Click a trait to leave it out. Name the group and **Add as new character**, or add it to an existing character, merge it with another group, or ignore it. Adding gives the character the group's four best views as pictures, which Magi uses.
- Expect a character to come back as more than one group now and then (close-ups, back views, dark scenes): "Same as group …?" suggests likely pairs, and merging keeps the bigger group. Characters seen fewer than three times are hidden under "Show small groups". Groups that look like a character you already added say so ("Looks like Seyoung: add to them"), so scanning later chapters picks up where you left off.
- On Chapters 1–3 of a colour webtoon it found the three main characters as clean groups, plus a fourth who first appears in Chapter 3. Body type ("petite", "tall") was never suggested in testing, and clothing rarely, since outfits change between scenes.

<p align="center">
  <img src="images/characters.png" width="80%" alt="Characters found: a group of 26 appearances of an older man in glasses, with no name found but the role Director, a description, a box to add him under his role, and buttons to add him, merge him or ignore him">
</p>

**Suggest names** (in the review, or ticked as *Then suggest names* when starting a scan, so finding and naming the characters is one job) asks your script writer (Settings → **Script writer**: Claude, Claude Code, another online service, or the local model if it reads pictures) who each group is. With Claude Code, one agent reads the sheets and answers. It's sent the biggest 30 groups still to review, as picture sheets with one labelled row per group, and for each group up to 18 lines read around its appearances: lines with a likely name first (an honorific such as -ssi or -nim, Mr./Ms., "my name is", a profile card), then panels where the group is seen alone, spread over the story. The character list and, once the script is written, the story so far go with them. One request (services that take few pictures get a few), run as a normal job; afterwards the review opens again.

- Each card then shows the suggestion ("Suggested: Choi Ha-eun · also Dr. Lee", or "A guess" when the writer wasn't sure) and has the name, other names, gender and a description of who they are in the story filled in, ahead of the traits. Change anything before adding. A group the writer calls an extra (background people, ads for the group's other series) gets **An extra: ignore**; one it says is another look of a bigger group gets "Same as group …?" and its name; one it matches to a listed character gets "The writer says …: add to them".
- **A character the story hasn't named yet** (the card says "no name found · also Director"): tick **Name not known yet: add them under their role** and the role becomes the name ("the Director", from the other names, or type it). The narrator is told the name isn't known and to call them that, as the story does, never inventing one; their card says so too. When a later chapter names them, a scan's suggestion that matches the face or the role offers "The writer says the Director is Kurosawa: name them and add", which gives them the name and keeps the role among their other names; typing the name into their card does the same.
- **Add all suggested** adds every suggested card that has a name, as the cards say now, biggest group first, after listing them for you to confirm. Cards with the same name become one character with all their pictures, a name already on the list (or among its other names) adds the group to that character, and the other names are added to the character's own. Extras and cards without a name stay.
- Matching names to groups from the text alone was tried first and wasn't enough: on a 55-chapter test series it found 4 of the 5 main characters and no one else. With Claude Opus 5.5, as if freshly scanned (no characters, no script yet), one request of 30 groups took 65 seconds and named all six main characters (two with their other names: a fake title, an online name), matched 9 smaller groups to them, and called 16 groups extras, including every ad for another series. It disagreed with an earlier hand naming on one big, mixed group, marking its answer a guess.

## From the series' page on AniList (Find the series)

With the **Find the series** plugin and the **AniList** source (both from Recap Studio's plugin list, Settings → Manage plugins), a project's characters can come from AniList.
- **In a new project:** search for the series at the top of New project; once you pick it, the **Characters** section lists its characters to tick.
- **In an existing project:** the **Characters** stage → **Find the series…** adds them.

Each comes with its name, other names, gender, a short description and a picture, marked "From AniList".

Characters added this way don't stop Make the recap's scan, as names you type in do. A new project is still scanned, and the review matches the groups found to them:
- by their pictures ("Looks like …: add to them")
- by the writer's names ("The writer says …: add to them")

Adding a group to one gives it the group's views from the chapters as pictures. See [Find the series](plugins.md#find-the-series).

The descriptions are AniList's, written by its volunteers: look them over, since the narrator goes by them.

## Speaker detection with Magi (optional add-on)

Magi v2 (Ragav Sachdeva, Gyungin Shin and Andrew Zisserman, University of Oxford) is a model built to transcribe manga: it finds the speech bubbles and characters on a page and guesses who says each line, naming characters by comparing them with pictures you give it. It is not part of the app; download it from **Settings → Reading comics** if you want it.

- **License: personal, research, non-commercial and not-for-profit use only**; anything else needs the author's permission. The app asks you to agree before downloading.
- The download is about 4.9 GB with an NVIDIA GPU (PyTorch 2.75 GB, the Magi model 2.06 GB, the rest small), about 2.3 GB for the CPU version, which is slow. It goes into its own Python environment in `data\addons\magi`, separate from the app's (Settings shows its size on disk once installed), and **Remove Magi** deletes it. Package versions are pinned, and so is the exact Magi code release that was reviewed, so an update on Hugging Face can't change what runs.
- Add 2–5 pictures of each character at the **Characters** stage (**+ Pictures…**, once Magi or the character scan is installed): from image files (or drop them on the character), or click a piece of a scene at Script and voice, drag a box around the character and **Add picture**. In a YouTube-safe project a drag draws a black box: press **Cut out a character picture instead** first.
- With **Find speakers with Magi when reading text** on, **Read text** also runs Magi on each chapter (about a minute for a 105-piece chapter on an RTX 5060 Ti, about 6.6 GB of video memory). Webtoon strips are cut into page-sized chunks in the gaps between panels; where a cut has to go through artwork, neighbouring chunks overlap so speech bubbles stay whole. Its guesses show in the open scene's **The pictures say** at Script and voice and are passed to the script writer, labelled as guesses: on a colour webtoon chapter it named the right speaker for about 6 lines in 10, and it tends to give captions, off-panel speakers and sounds from TVs or videos to whoever is drawn nearby. Continue skips chapters Magi has already read; Redo runs it again (do that after adding pictures). Detecting a chapter's panels again clears its guesses.
