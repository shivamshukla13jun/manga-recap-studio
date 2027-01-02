# Plugins

Plugins need Recap Studio 0.2.0 or later; their current versions are drawn with 0.5.0's look, so use 0.5.0 or later. They add features to Recap Studio: so far **Find the series**, the **Trending finder**, the **Overnight queue**, the **Watched folder**, **New chapters on a schedule**, **Autopilot**, **Site check**, **When a video is done**, **Post to YouTube**, **Post to TikTok**, **Branding**, **Advanced Cutting**, **Recaps in Spanish**, **Reading Spanish comics** and **EPUB comics**. They come from Recap Studio's own plugin list, [maga-recap-plugins](https://github.com/shivamshukla13jun/maga-recap-plugins), made alongside the app. The list also has sources for series' details: AniList, Kitsu and MangaUpdates. Getting chapters from sites is a different kind of plugin that members bring themselves: see [Getting chapters from sites](sources.md).

## Installing

**Settings → Manage plugins → Show the plugins** shows Recap Studio's list, with **Install** and, when the list has a newer version, **Update**. Each file is checked against the list's SHA-256 before it's installed. **Update all** (beside Show the plugins) downloads every plugin again from its list — Recap Studio's own list and every source list in Settings → Sources — even the ones already up to date, so everything here is the lists' current files; new ones on the lists are installed, ones you removed stay removed, and each plugin keeps whether it's switched on. Feature plugins ask for a restart before they run.

- **When it starts working:** a plugin that adds features starts the next time Recap Studio starts. Settings → Manage plugins says so, with **Restart now**: the app closes and opens again (a running job stops where it is, as when the app is closed, and **Continue** picks it up; it asks first). Sources from the list, such as AniList, work at once and show up in Settings → Sources.
- **Switching off or removing:** each plugin can be switched off. Plugins installed from the list can also be removed. Both take effect from the next start.
- **Where they go:** plugins that add features go in `data\plugins\<id>\`, and the files they keep in `data\plugin-data\<id>\`.
- **Why only this list:** a plugin that adds features runs inside the app, with all its access. So only Recap Studio's own list can install one, and another list's are never shown. Lists members share install sources only.
- **Full Suite:** the edition that comes with every plugin that adds features already installed, in the app's own `plugins\` folder. They're switched on and off like the others, and come up to date with the app (or sooner, from the list: when both places have a plugin, the newer version is used). Lite, the other edition, comes with none. The sources (AniList, Kitsu, MangaUpdates) are installed from the list in either edition. See [Install](install.md#download-and-install).

## Find the series

Search for a series instead of typing its name. It names the project, sets its kind and fills in its characters. It searches every source that can search: AniList, Kitsu and MangaUpdates from the list, and any source plugins of your own.

**A new project**
1. **＋ New project** (in the rail, or the card in the library) opens New project. With the plugin on, its first section, **The series**, starts with a search box and **Search**: type the series' name and press **Search** (or Enter). Type something else and press **Search** to try again.
2. Results are grouped by source, with sources that list characters first. Each source's results show as soon as it answers, so you can pick one while slower sites are still being asked (Find the series 1.2.0; on Recap Studio 0.2.6 and later the search is also quicker).
3. Picking a series names the project after it and picks what kind of comic it is: manga for a series from Japan; webtoon for one from Korea, China or Taiwan; comic for any other. Check it: a Korean series printed as pages exists too. **Pick another** goes back to the results.
4. New project's **Characters** section (**Characters from AniList**, say) lists the series' characters, with their pictures and roles (main, supporting, background). The main characters are ticked, and supporting ones up to 15 in all. **Main and supporting**, **All** and **None** change the ticks.
5. The ticked characters are added when the project is created, each with:
   - its name
   - its other names (as aliases)
   - its gender
   - a short description
   - its picture
   - a mark saying where it came from ("From AniList" at the Characters stage)
6. **The character scan still runs**, if **Find the characters** is ticked in that section. Characters marked as preloaded don't stop Make the recap's scan, as names typed in by hand do. The review then matches what the scan found to them:
   - **By picture:** a group that looks like a preloaded character's picture says "Looks like …: add to them".
   - **By name:** Suggest names gets the preloaded cast as the character list, so the writer can say a group is one of them ("The writer says …: add to them").

   Adding a group to a preloaded character gives it the group's best views from the chapters as more pictures. Groups that aren't one of them get names suggested as usual. With **Trust them**, the writer's matches are added without asking.
7. **Its characters from AniList** (Find the series 1.2.0): a series picked from one of your own source plugins (for its chapters) has no characters of its own, so **Get characters from AniList** is under it (and one button for each other source with characters, such as Kitsu). It looks for the same series there by its title. One called the same is taken; when it isn't sure, the closest few are shown to pick from. **Not this one** shows them again. The characters then come from AniList, as if you'd picked the series there, and the project's chapters still come from your source.
8. **Its chapters, from a source that has them** (Find the series 1.1.0): when the series picked comes from one of your own source plugins for its site (not AniList, Kitsu or MangaUpdates, which have none), **Get its chapters from … once the project is made** is ticked under it. Once the project is made, every chapter is got, as **Get chapters from a site** would (a Getting chapters job, placed by their numbers). Untick it to get them yourself; the choice is kept for next time. A site that wants its check for a person first is offered to Site check, and Get chapters can try again once it's passed.

**From the Trending finder:** its **Make a project** opens New project with the series already picked, from the same site, when that site is one of your sources (AniList or MangaUpdates). Without it, the series is searched for by its name.

**A project that already exists:** at the **Characters** stage, **Find the series…** (beside Find characters…) searches for the project's name.
- Characters already in the list (by name) are marked and left as they are.
- **Add N characters** adds the ticked ones.

**Good to know**
- **The descriptions are the site's, and the narrator goes by them.** Look them over at the Characters stage. AniList's marked spoilers are left out, but unmarked ones can slip through.
- **The pictures do two jobs.** They let the [character scan](characters.md) match the groups it finds to these characters, and they're what [Magi's speaker detection](characters.md#speaker-detection-with-magi-optional-add-on) compares against.
- **How well a site's picture matches:** tried once so far, on the Black Jack sample's scan.
  - AniList's one picture of Saito came out as the same character as his group from the chapters (122 appearances), at a difference of 0.172. Under 0.21 counts as the same character, and under 0.26 is suggested.
  - It didn't match the hospital director's group (0.294).
  - Other series' art, and characters whose picture is cover art in another style, may match less well. The writer's names are the second check.
- **It needs a source that can search.** Without one, it says to install AniList.

## Trending finder

The series trending now, to pick the next one to recap. **Trending…** in the rail's **Automation** section opens them, from two public APIs (no account or key):

- **AniList:** what its members are reading and adding to their lists most these days (**Trending now**), the ones among them that started in the past year (**New and trending**), and the **Most popular** and **Best rated** of all.
- **MangaUpdates:** the series whose pages its readers looked at most this week, this month, these three months or this year. They mostly read scanlations, so it leans to manhwa and to what's being translated now.

**Narrowing it:** by kind (manga from Japan, manhwa from Korea, manhua from China, or on MangaUpdates other comics, such as English webcomics), by genre, and on AniList by whether it's still coming out or finished. Adult series are left out unless **Adult series too** is ticked. Series MangaUpdates marks Lolicon or Shotacon are always left out. The list you looked at last opens next time.

**Each series:** its place on the list, its cover, type, year, whether it's finished, its score, and on AniList how many members have it on their lists. Picking one shows its other titles, genres, chapters (when AniList knows them) and description, with **Open on AniList** (or MangaUpdates) in your browser.

**Series you already have:** a series a project is named after (by any of its titles, without case or punctuation) is marked **Your project**.

**Make a project** opens New project, named after the series and set to its kind. With Find the series installed, the series is already picked there, from the same site, so its characters are in New project's **Characters** section. Needs Recap Studio 0.2.2 or later.

**Its chapters:** once the project is made, **Get chapters from a site** opens and searches all your own sources for the series: its title, then its other titles, until a search finds something. These are the chapter sources you added in Settings → Sources (a plugin of yours, or a Suwayomi server): AniList and MangaUpdates have no chapters, and the plugin list has no scrapers. What happens next, set in **Settings → Trending finder → After Make a project → Its chapters**:
- **Look for them in my sources, and show what's found** (the default): a series called exactly that, in one of your sources only, opens straight to its chapters, all ticked, for **Get chapters**. Otherwise the results are shown, grouped by source, to pick from.
- **Get them all straight away, when one of my sources has a series called that:** when one of your sources has a series called exactly that, every chapter is got without asking, and a message says from where. Otherwise the results are shown, as above.
- **Don't look for them.**

With no source that can search, nothing opens, and the series' panel says so. Needs Recap Studio 0.2.3 or later.

**Good to know**
- **The services' terms:** AniList's API is free for non-commercial use. MangaUpdates' asks for credit, which the list gives at its foot, and for spacing and caching requests: the plugin asks it at most once a second, and keeps each answer for an hour (AniList's for 15 minutes).
- **Kitsu** isn't one of the sites: its trending list is ten series of every kind, with no way to narrow it.

## Overnight queue

Make the recap for several projects, one after another, while you're away. **Overnight queue** is in the rail's **Automation** section, and its panel is under the projects in the library.

1. **Pick the projects:** tick them (projects with chapters are listed) and put them in order with ↑ and ↓. Each gets Make the recap: whatever isn't done yet, as its own button does.
2. **When it starts:** now, or **Start at** a time. It waits until then, and the app has to stay open.
3. **When it stops:** **Stop at** a time pauses the project running then, and no other one starts. Resume it when you're back. Without a stop time, it runs until every project has had its turn.
4. **When a project stops to ask you something** (names to check, the scan group's pages, a problem with your script writer or voice):
   - **Leave it for the morning** (the default): its job is cancelled where it waited, and the next project starts. Nothing it did is lost; answer it, then **Continue the recap**.
   - **Wait for me:** the queue waits until you answer.

While it runs, the rail button's chip shows how far it is ("2 of 5"; "3 waiting" before it starts, "done ✓" after). The dialog shows each project's state: waiting, running (with its step), done, left for you (with what it asked), or failed (with why). **Stop the queue** starts no other project and lets the running one finish its job.

The queue is kept in `data\plugin-data\overnight-queue\queue.json`. If the app closes, the queue carries on when it opens again, and the project that was running starts again where it stopped.

## Watched folder

Drop chapters into a folder, and they're added to their project and, if you like, recapped. It's set up in **Settings → Watched folder**.

1. **Choose a folder of its own** (not the projects folder).
2. **Make a folder in it for each project, named after the project.** Drop that project's chapters in there: folders of pictures, `.zip` or `.cbz` (or `.epub`, with EPUB comics). For example: `D:\Comics to recap\Give My Regards to Black Jack\Chapter 12.cbz`.
3. **It looks every 30 seconds while the app is open.** A chapter is added once it has stayed the same for 20 seconds, so one still copying waits. It's numbered and placed as Add chapters does it, and it isn't added again: a chapter already in the project, from the same place or with the same name, is passed over.
4. **Make the recap for the chapters it adds** (on by default) starts the project's recap once it has no other job running.
5. **A folder named after no project makes a new one** (off by default), with the last project's choices.

**Nothing is moved or deleted.** Chapters made of pictures are read from where they are, as with Add chapters, so leave them there. Settings shows when it last looked, what's still copying, and what it has added. **Look now** looks straight away.

## New chapters on a schedule

Projects made from a site (Get chapters from a site) are checked for new chapters on the days and at the time you choose. It gets nothing by itself: it checks, and gets chapters, through the source the project's chapters came from (your own plugin, gallery-dl or Suwayomi), as **Check for new chapters** and **Get chapters** do.

1. **When:** Settings → New chapters on a schedule: the days (all by default, or the day a series comes out) and the time. Recap Studio has to be open then; if it isn't, it checks when it next opens. **Check now** checks straight away.
2. **What each project does with its new chapters,** in that same section or in the project's panel beside the stages (its Plugins section):
   - **Don't check.**
   - **Check, and tell me:** the count shows, as with the check when the app starts.
   - **Get them** (the default): a "Getting chapters" job, placed by their numbers.
   - **Get them, and recap just them:** then Make the recap for the new chapters alone, so the video is of them ("Solo Leveling - Chapter 12 to Chapter 14.mp4"). The script writer still gets the earlier chapters' summaries.
   - **Get them, and make the whole recap:** then Make the recap for the whole project.
3. **A project with a job running** gets its chapters once that job has finished. A chapter is never got twice: one the project has, or was told to pass over, isn't new.

A new project starts from the last project's choice, as it does for the kind of comic. Settings lists what each check found and did. The settings and that list are kept in `data\plugin-data\new-chapters\`.

## Autopilot

Sit back. On the days and at the time you choose, Autopilot reads a chart of your own sources (Popular, Trending, Hot: whatever lists they offer), takes the series still coming out, gets their newest chapters into projects and makes the recaps, one series after another. With Post to YouTube connected, the videos it makes go up by themselves. **Autopilot** is in the rail's Automation section (its chip: the next flight's day and time, or where a flight is); the home page's Autopilot panel and Settings → Autopilot say the same (the next flight, the last one) with Dry run, Fly now and the way into the cockpit. It gets nothing by itself: the charts, the series and the chapters come through the sources you added (Settings → Sources), as Get chapters does.

1. **Settings** (the cockpit's Settings view):
   - **On**, and **when**: the days and the time. Recap Studio has to be open then (a server is always open); a time missed while it was closed is made up for when it next opens. Off, it still runs when you say **Run now**.
   - **Charts:** tick the lists of your sources to read; each run reads each one's first page. Charts of NSFW sources are offered only when you allow them below.
   - **How much:** the number of series taken from each chart (the first from the top that pass the sieve below); how recent a series' newest chapter has to be for it to count as still coming out (45 days by default; a series whose chapters carry no dates is taken, since nothing says it's over; 0 looks at no dates); the newest chapters a series gets the first time it's seen (2 by default) and at most how many new ones a run after that (5); and the chapters a run may get in all (10), which is what your script writer and voice will be billed for.
   - **Skip:** words a series' title mustn't have (one a line).
   - **The recap:** Make the recap for just the chapters it got, so the video is of them, as New chapters on a schedule does, or for the whole project.
   - **YouTube:** with [Post to YouTube](#post-to-youtube) installed and a channel connected, the projects it makes are set to post their video when it's made, as private, unlisted or public. Projects it finds already made keep their own choice.
2. **Dry run** shows what a run would do now, with what it passed over and why (on the skip list, finished or stalled, an NSFW source, no new chapters, a site that wants its check for a person), without getting anything. **Run now** does it.
3. **A run,** series by series: the project (one it made or used before, else any project got from the same source, else a new one named after the series, with the last project's choices, the kind of comic the source says, and nothing set to stop and ask), a Getting chapters job, then Make the recap. The app does one job at a time, so a project with a job of its own waits for it. **Stop after this one** lets the job going on finish and starts no other series; chapters got but not yet recapped are recapped first thing next run.
4. **A recap that stops to ask something** (a key, credit or a service that's busy, the wording check when a project is YouTube-safe) ends the run: its job is cancelled where it waited (nothing it did is lost), and that project's recap is first next time. The cockpit's log says what was asked. A site that wants Cloudflare's check for a person is passed over: pass it yourself with [Site check](#site-check), and the next run gets it.

The cockpit shows the run going on (each series' step), the last plan, past runs' digests and the log. The settings, the series it has seen, the run and its log are kept in `data\plugin-data\autopilot\`. Nothing is ever deleted: the projects it makes are projects like any other.

## Site check

Needs Recap Studio 0.2.4 or later. Some sites answer programs with **Cloudflare's check for a person** (a "Just a moment…" page that runs a script in a browser, sometimes with a box to tick) instead of their pages, so your sources get nothing from them. Site check lets you pass that check yourself, in a window.

1. **When a site asks:** Get chapters says "… wants to check you're a person first", and Site check offers **Open the site**. A small window of the app's own browser (Edge WebView2, like the app's window) opens on the page that asked.
2. **You pass the check there:** wait while it runs, or tick its box. The window is only ever opened when you ask, and nothing in it is clicked for you.
3. **Then try again:** once the site's own page shows, the window closes. Your source plugins' requests to that site, and the pictures Recap Studio downloads from it, carry the pass until it runs out. The site decides how long that is: often 30 minutes, sometimes days. Then it asks again, and so does Recap Studio.

**Settings → Site check** lists the passes (with when each runs out, and **Forget**) and the sites that have asked, each with **Open the site**. You can also pass a site's check ahead of time, from its address. A site that asked while you were away (**New chapters on a schedule** at night) waits there: that check couldn't go ahead, and the next one can once you've passed it.

**Good to know**
- **What a pass is:** the site's cookies, Cloudflare's `cf_clearance` among them, and the window's browser name, which the pass is tied to. Only sent to that site. Kept in `data\plugin-data\site-check\passes.json`, so a pass outlives a restart.
- **Sites a window can't help with:** some sites look at more than the pass, such as how the connection itself looks, which only a real browser has. When a site refuses a pass you've just got, Site check says so, and that site's chapters can't be got this way.
- **Only in the app's own window:** when Recap Studio is opened in a browser instead (`--browser`), there's no window to open, and Settings says so. A server (`--server`) has no window either, so it can't pass a site's check (1.0.1 says so).
- **For your own sources:** it works with source plugins you added (from a file or a list), not gallery-dl or Suwayomi, which have their own ways.

## When a video is done

What happens each time a project's video is made (by Make the recap or Render video), set in **Settings → When a video is done**:
- **Copy it to a folder:** each part of the video, in a folder named after the project if you like, with its subtitles, its thumbnail and its Shorts when ticked. A file is copied under a passing name and renamed when it's complete, so a program watching that folder never takes a half-copied file.
- **Run a command:** run in the project's output folder, with these filled in, each in quotes: `{video}` (the first part), `{videos}` (every part), `{srt}`, `{thumbnail}`, `{folder}`, `{project}`, `{title}` (the suggested YouTube title) and `{copy}` (the copied video). They're also in the variables `RECAP_VIDEO`, `RECAP_PROJECT` and so on. Nothing in a value can break out of its quotes (from 1.1.0): on Linux they're the shell's single quotes, so a title with `$(…)` in it runs nothing, and on Windows a `"` in one is left out. The last line it prints is shown in Settings. It can only be set in the app's own window, never by a web page. On a server, its own page sets it, behind its login (from 1.1.1).
- **Tell your phone:** through [ntfy](https://ntfy.sh), a free app for Android and iPhone: install it, press **Make one up** in Settings for a topic nobody could guess, subscribe to it in ntfy, and this PC posts to it. Anyone who knows a topic's name can read it, so keep the made-up one (or run your own ntfy server and give its address). And/or a webhook: Discord's and Slack's get a message; any other gets the details as JSON (the project's and files' names, never this PC's paths). **Send a test** checks it.
- **What it tells:** **When a video is done**, **When a recap stops to ask you something** (names to check, the scan group's pages, a problem with your script writer or voice; once each time) and **When a recap fails**. All three are ticked at first.

The copying and the command run on their own, one video after another, so the next job doesn't wait for them. A project can be left out in its settings panel (Plugins, shown on every stage). **Copy, run and tell now** with the finished video's buttons (the Video stage) does it for that video straight away.

## Branding

Your channel's logo in a corner of every video, and an intro and an outro before and after each part. Set once in **Settings → Branding**; each project chooses in its settings panel (Plugins): the logo, intro and outro (the default), the logo only, the intro and outro only, or none.

- **The logo:** a picture (a PNG with a see-through background looks best), in a corner, small, medium or large, and how opaque. It's drawn into each chapter as it's rendered, so the Shorts have it too, and changing it renders the chapters again.
- **The intro and outro:** a clip of up to 2 minutes with its sound (`.mp4`, `.mov`, `.webm` and the like), or a picture shown for a few seconds. Each is fitted to the project's video (black bars where the shapes differ, as a 4:3 clip in a 16:9 video) and added to each part once the parts are joined. The recap's own picture isn't encoded again: the intro is made with the same encoder and the three are joined as they are (checked at each join; encoded again only if a join doesn't play cleanly, and the job says so). The subtitles and the YouTube chapter list move along with the intro (the first chapter still starts at 0:00, as YouTube wants).
- **Not in:** the Shorts (cut before) and Export for editors.

Its files are kept in `data\plugin-data\branding\`.

## Advanced Cutting

Cuts a finished video into pieces, each starting where a chapter starts, with its own subtitles and YouTube chapter list. Nothing is encoded again: the pieces are copied out of the video as they are, so even a 25-hour video is cut in a few minutes. The whole video stays as it is.

- **How to cut it:**
  - **By size:** each piece under so many GB, with as many whole chapters as fit. A GB here is 1,000,000,000 bytes, so a piece is under its size however it's counted (Windows shows 1.5 GB as 1.39 GB).
  - **By chapters:** so many chapters in each piece.
  - **By length:** each piece up to so many hours.
- **A chapter too big for a piece** (by size or by length) is cut inside it, and the next piece says "continued" (`Solo Leveling - Part 4 (Ch.012 continued to Ch.015).mp4`).
- **When:** the Video stage → **Cut the video…** (choose how, then **Cut**), or each time a project's video is made, when its settings panel says so ("Cut its video into pieces when it's made"). Both use the choices in Settings → Advanced Cutting; the dialog changes them there.
- **Where the pieces go:** the project's output folder, in `Pieces`, or a folder of yours, in a folder named after the project if you like (a NAS, say: each piece is copied under a passing name and renamed once it's complete). A folder of yours has to be there already: one on a drive or share that isn't connected is refused, rather than made again on the computer's own disk. They're named as the app names its parts: `Solo Leveling - Part 2 (Ch.040 to Ch.074).mp4`, with `.srt` and ` - YouTube chapters.txt` beside it. A cut made again replaces the pieces the one before made in that folder. A cut that's stopped keeps what it had made.
- **On a server** (`--server`): the folder is one on the server (a mounted share, say), which the user the server runs as (`recap-studio`, with its install script) must be allowed to write in. Cut the video… lists the last cut's pieces with links to save each one, its subtitles and its chapter list on the device you're on.
- **With the app's own parts** (the Video stage's panel → **Video settings** → **More settings** → **Split into parts**), each part is cut, and the pieces are numbered on across them.
- **Each piece is checked** once it's cut: its size, its length, and that it plays at both ends. One that came out over its size is cut again with less in it.
- **How it finds the cuts:** the app draws each chapter on its own, so each starts on a keyframe (a frame a video can start on): the plugin finds it from the chapter's mark in the YouTube chapter list, and adds up each frame's and each bit of sound's size to know how big a piece will be.
- **How it cuts:** the picture is cut at those keyframes, then each piece gets its sound from the same moment to the same length, read on its own. Cut together, the end of a piece's sound would go to the next piece: a keyframe is stored a moment ahead of the time it's shown, and the sound stored after it would go with it. Tried with ffmpeg 4.2 (older than any Linux the server supports, which uses its Linux's own ffmpeg when it has one) and 5.1.
- **Good to know:** the cutting runs on its own, one video after another, so the next job doesn't wait for it, and stops if the project's video is made again meanwhile. Settings → Advanced Cutting shows the cut being made (with **Stop**) and what happened. Post to YouTube and When a video is done still take the whole video. The plugin's files are kept in `data\plugin-data\advanced-cutting\`.

## Post to YouTube

Posts a project's video to your YouTube channel from Publish, and its Shorts from the Shorts tab, each after you've seen and confirmed it.

**Setting it up, once** (Settings → YouTube). Google lets a program upload to a channel only through an OAuth client of your own. It's free, and made in [Google Cloud Console](https://console.cloud.google.com). The wiki's [step-by-step walkthrough](https://github.com/shivamshukla13jun/maga-recap-plugins/wiki/Connecting-your-YouTube-channel) has every click, the audit, and what to do when something goes wrong (Settings links to it too). In short:
1. Make a project, and turn on the **YouTube Data API v3**.
2. Set up its sign-in (**Google Auth Platform**, External), then **publish it** (Audience → Publish app). Left in Testing, Google signs you out every 7 days. Published but not verified by Google is fine for your own use: Google warns at sign-in that it isn't verified, and you continue past it.
3. Make an **OAuth client** of the type **Desktop app**. Add its JSON file in Settings → YouTube, or paste its client ID and secret.
4. **Connect your channel.** Google's sign-in page opens in your browser. Recap Studio never sees your password: Google sends the answer to a one-time address on this PC, and only the lasting sign-in (a refresh token) is kept, in `data\plugin-data\youtube-post\token.json`. **Disconnect** takes the access back. On a server (from 1.1.0), that one-time address is on the server, not your computer: after you allow it, your browser shows an address starting with `http://127.0.0.1` that doesn't open. Copy it from the address bar into Settings → YouTube, and **Finish connecting**.

**Two limits that are YouTube's, not the app's:**
- **Private until audited.** Until your Google project passes YouTube's API compliance audit (a form, reviewed by Google), YouTube keeps every video uploaded through it private, whatever privacy you choose. YouTube's [own documentation](https://developers.google.com/youtube/v3/docs/videos/insert) says so for projects made since July 2020.
- **About 6 uploads a day.** A Google project gets a daily quota, and an upload uses most of it. When it runs out, posting stops with a note and the rest go up after it resets, the next day. A project's Shorts can take a few days.

**Choosing, per project**
- **In New project:** a section at its end, **Posting to YouTube**: **Don't post it**, or **Post it to YouTube** as soon as Make the recap (or Render video) finishes it; and who sees it.
- **Later:** Publish → Where it goes → **Post to YouTube…** shows what the project posts and where each stands: not posted yet, posted (with its link), made again since it was posted, or the day a Short goes up. Beside that, the title (the suggested one by default) and the description; who sees it, a time to make it public (Private only), the subtitles and playlist, and whether it posts by itself. **Post now** posts what isn't posted yet. **Also post again what was made again** re-posts a video rendered since.

**What's posted**
- **Each part of the video**, with its title ("(Part 2)" when there are parts), a description from the template in Settings (with the part's YouTube chapter list, `{chapters}`, when the project lists its chapters), the thumbnail in use at Publish, the category and tags from Settings, and not made for kids.
- **Its Shorts** are never posted from Publish. In the **Shorts** tab, **Upload to YouTube…** lists them, all ticked: untick the ones you don't want, set their title, tags and who sees them, then upload them all now or one a day at a time you choose. Past YouTube's daily limit, the rest carry on the next day by themselves, while Recap Studio is open; **Stop the … waiting** takes them off. Each is titled "… (Part N)"; its description links the full recap once that's on YouTube, asks viewers to subscribe, and ends with `#Shorts` and the tags as hashtags (the text is set in Settings → YouTube). If the video itself is scheduled to go public later, the Shorts wait and go up after it. Landscape Shorts from before the Shorts tab aren't posted: make them again.
- **Its subtitles**, if ticked: the `.srt` the app made, uploaded as the video's English captions, so YouTube shows the narration word for word instead of its automatic captions.
- **A playlist**, if chosen: one of the channel's playlists, or one named after the series (made the first time, then reused). The video's parts go in, in order; its Shorts too if ticked when they're uploaded.
- **Nothing is posted twice.** A video made again is only posted again when you ask. Subtitles and playlists are added later to videos posted without them, the next time the project posts.

**Playlists and subtitles need a wider permission.** Uploading only needs "upload videos"; these need "manage your YouTube videos" (YouTube's `youtube.force-ssl` permission). Settings → YouTube → **Also allow playlists and subtitles** asks Google for it the next time you connect. Without it, the job posts the video and notes that they need it. They use quota too: 400 units for subtitles, 50 for each video added to a playlist.

**How it posts:** posting is a job of its own, "Posting to YouTube", with progress, Pause and Cancel. Uploads go up in 8 MB pieces, and a piece that fails is retried from where YouTube says it got to.

**Good to know**
- **Thumbnails:** YouTube takes custom thumbnails only from a verified channel; otherwise the video is posted and the job says the thumbnail wasn't set.
- **YouTube-safe projects:** post them as Private, set the age restriction in YouTube Studio, then publish.
- **The age restriction** can't be set through YouTube's API (its field can be read, not set): set it in YouTube Studio.
- **How far it's been tried:** on a real channel, the setup in the wiki, connecting, and posting a video with its custom thumbnail. Subtitles, playlists, Shorts, the quota and errors were tested against a stand-in for Google's services on this PC.

## Post to TikTok

Posts a project's video to your TikTok account: when the video is made, or when you say. A video in several pieces goes up as a numbered series.

**Setting it up, once** (Settings → Post to TikTok). TikTok lets a program post only through a TikTok app of your own. It's free, and made on [TikTok for Developers](https://developers.tiktok.com):
1. **Manage apps → Connect an app**, with **Desktop** as its platform (TikTok asks for your website's address).
2. Add **Login Kit**, with this redirect URI: `http://127.0.0.1:*/callback/` (the `*` lets the sign-in come back on any port).
3. Add the **Content Posting API**, and switch on **Direct Post**.
4. Copy the app's **client key** and **client secret** into Settings → Post to TikTok. They're kept only on this PC, in `data\plugin-data\post-to-tiktok\client.json`. To try it before TikTok reviews the app, use a **Sandbox** (on your app's page), with your own TikTok account as one of its target users.
5. **Connect your account.** TikTok's sign-in page opens in your browser. Recap Studio never sees your password: TikTok sends the answer to a one-time address on this PC, and the sign-in is kept in `token.json` beside it. TikTok hands out a new lasting sign-in each time it's renewed, and the newest is kept. **Disconnect** takes the access back. On a server, as with Post to YouTube: after you allow it, copy the address starting with `http://127.0.0.1` that doesn't open into Settings, and **Finish connecting**.

**TikTok's rules, not the app's** (from TikTok's documentation, November 2026):
- **Only you see it until TikTok audits your app.** An app TikTok hasn't audited posts everything as private ("Only you"), only to a **private account** (in TikTok: Settings and privacy → Privacy → Private account), and for up to 5 accounts a day. The audit is TikTok's own review of the app, asked for on TikTok for Developers. Until you tick **My app has passed TikTok's audit for posting** in Settings, every post is Only you, whatever a project says. To make one public later, make the account public, then set that post to Everyone in TikTok.
- **Public only when TikTok says so.** Once your app is audited, you choose who sees the posts: Everyone, your followers, friends, or only you (just the ones TikTok offers your account at the time). There's no default: nothing is posted until you've chosen. A post you asked to be public is only shown as public once TikTok gives its public address, after its own checks (usually within a minute, sometimes hours). Until then the app says "not public yet".
- **Up to 10 minutes.** TikTok takes videos of up to 10 minutes this way, and from many accounts only 3 or 5. The plugin asks TikTok each time, and a video longer than your account may post is refused before anything is sent, saying so. A whole recap is usually longer: post its Shorts, or cut it with Advanced Cutting by length (0.15 hours is 9 minutes).
- **About 15 posts a day** for each account, counted across every app that posts to it, and 6 a minute. The plugin waits 30 seconds between posts, and when TikTok says "too many requests" it waits and asks again. When the day's posts are used up, posting stops with a note, and the rest go up later (it tries again 3 hours after).
- **What TikTok asks to be shown before you post:** "By posting, you agree to TikTok's Music Usage Confirmation" (and its Branded Content Policy, for branded content). Comments, duets and stitches are off until you tick them, and greyed out when your account doesn't allow them.

**Choosing, per project**
- **Post it to TikTok when its video is made:** in the project's settings panel (Plugins), or the tick in Post to TikTok…. It posts as soon as Make the recap (or Render video) finishes. For Advanced Cutting's pieces, it waits until they're cut (up to 12 hours).
- **Post to TikTok…** (Publish → Where it goes) asks TikTok what your account can post now, then shows: the account it posts to; what it posts (the whole video or its parts, its Shorts, Advanced Cutting's pieces) and where each one stands (not posted yet, posted and who sees it, sent and still processing, made again since it was posted); the first video, to look at; the caption (the title: Post to YouTube's for the project, else the suggested YouTube title; a description; the series' hashtag); who sees it, with comments, duets and stitches; and whether it posts by itself. **Post now** posts what isn't posted yet. **Also post what was made again** re-posts a video rendered since.

**What it posts.** You pick one of these, in Settings (for every project) or in Post to TikTok… (for one):
- **The whole video**, or **its parts** when the app splits it (the Video stage's panel → **Video settings** → **More settings** → **Split into parts**).
- **Its Shorts**, the ones the app cuts into the output folder's `shorts` folder.
- **Advanced Cutting's pieces**, from its last cut of the video (in the folder its Settings name).

**Linked parts.** Several videos go up as a series, in order, one after another: "Solo Leveling (Part 2 of 5)", with "Every part: #SoloLevelingRecap" at the end of each caption. TikTok's API can't add comments, playlists or links, so "linked" means that hashtag: tapping it on any part shows the others. It also shows other people's videos with the same hashtag, so make it your own if you like (it starts as the series' name and "Recap"). Your profile shows the newest first, so Part 1 is at the bottom of the series. TikTok's own playlists can gather the parts too, in the TikTok app, for accounts that have them.

**The caption:** the title (with "(Part 2 of 5)" in a series), the description if there is one (yours, else Post to YouTube's for the project, without its chapter list), the series' hashtag, and the hashtags from Settings, cut to TikTok's 2,200 characters (the description first). You can change any of it before posting. Settings can also label every post as **AI-generated** (TikTok's own label) and set a **content disclosure** (your own brand, or branded content for someone else).

**Nothing is posted twice.** Each video is kept in `posted.json` by its file's name and size, with TikTok's number for the post, as soon as TikTok has been told it's coming. A video TikTok was still processing when the job ended (or the app closed) is looked up the next time, not sent again. A video made again is only posted again when you ask.

**How it posts:** posting is a job of its own, "Posting to TikTok", with progress, Pause and Cancel. Videos go up in 10 MB pieces, and a piece that fails is sent again. TikTok can take a few minutes to process a video before it shows on your profile. Settings → Post to TikTok lists what it has posted, and what it couldn't, with why.

**Good to know**
- **How far it's been tried:** only against a stand-in for TikTok on this PC, made from TikTok's documentation: connecting, posting in pieces, a series, the limits and the errors. Not yet on a real TikTok account.
- **Its files** are in `data\plugin-data\post-to-tiktok\`: your app's key and secret, the sign-in, the settings, each project's choices, and what's been posted.

## Recaps in Spanish

A project's recap narrated in Spanish, Latin American or from Spain, whatever language the comic is in.

- **Choosing it:** New project → **Language of the recap** (under the comic's own language), or later the settings panel's Plugins section. New projects start from the last project's choice, as they do for the kind of comic.
- **What changes, for that project only:**
  - **The narration:** the script writer is told to write every line in Spanish, natural and spoken, keeping the characters' names as the character list spells them.
  - **The voice:** the local voices read Spanish with the language set in Settings → Voice (Chatterbox speaks it among its languages); Microsoft Edge's with the region's (Dalia or Jorge for Latin America, Elvira or Álvaro for Spain); ElevenLabs keeps your voice and uses its multilingual model. Settings → Recaps in Spanish can fix the voice as female or male. Your app-wide voice doesn't change, for other projects.
  - **The subtitles and the captions** come from the narration, so they're in Spanish. The captions' words are timed by the voice's pauses, since the speech recognizer only knows English.
  - **The suggested YouTube title** and the thumbnail's words are in Spanish ("| Resumen de manga").
- **Good to know:** YouTube-safe's check of the narration's wording only reads English, so read a Spanish script yourself before an age-restricted upload.

## Reading Spanish comics

A comic in Spanish (a raw) is read in Spanish, then your script writer translates it into English before the narration is written, as Korean, Chinese and Japanese ones are (the Translate step). The English can be lettered into the pictures too.

- **Choosing it:** New project's **Its text is in** → **Spanish**, or later the Chapters stage's panel → **Its text**.
- **Its text reader:** PaddleOCR's PP-OCRv5 (Apache 2.0): the text finder the Korean, Chinese and Japanese reader uses, and the recognizer for Latin-alphabet languages, which reads accents, ñ and ¿. Its alphabet has no ¡: on lettering in capitals it reads one as a small "i", which is turned back into ¡ ("iSI NO QUIERES" becomes "¡SI NO QUIERES"); elsewhere it's left out ("¡Ay, no!" is read as "Ay, no!"), and the translator, who sees the picture too, isn't misled by it. It's downloaded the first time a Spanish project's text is read (about 13 MB, into `data\addons\reading-spanish`, pinned and checked against its checksums), or from Settings → Reading Spanish comics, which can remove it too.
- **Tried on a real Spanish webtoon:** three chapters of a Spanish scanlation (698 pieces, 910 bubbles, read in under a minute on the CPU). Dialogue reads well, accents and ñ included. Two mistakes it made every time are put right: RapidOCR's check for upside-down words is off, since it turned "NO" into "ON" (both letters look the same upside down) and "ESTAMOS" into "SOROSS"; and in capitals, a small letter read in place of a capital ("AH, sí.") is made a capital. Sound effects drawn into the art come out as scraps ("J 7 1"). The scan group's pages are left out by their Spanish words too (traducción, "estamos reclutando", "lee antes en"). Then the rest of the recap, with Claude Code (Opus) writing: Translate (about 12 minutes a chapter) read the misread lines right from the pictures and marked the scraps and the scan site's watermarks as sound effects or not text; the English lettered in fitted the bubbles in their colours, with the signs and the series' title logo in caption boxes; then the script (173 scenes), the voice and a 26-minute video. Speech on dark, textured bubbles stays in Spanish: the lettering paints out plain backgrounds only.
- **Together with Recaps in Spanish**, a Spanish comic can be recapped in Spanish: it's still read, translated into English for the script writer to understand, and narrated in Spanish.

## EPUB comics

Chapters imported from a comic's `.epub` as from a `.cbz`: with **Import a folder…**, by dropping the file on a project, and by the Watched folder.

- **A volume is split into its chapters** when its table of contents names two or more. Each becomes a chapter of the project, named as the contents name it ("Chapter 3"), in the book's order; an entry for the volume above its chapters gives way to them.
- **Pages that aren't the story:** the cover, title and colour pages before the first chapter go with it. The contents, copyright, newsletter and advertisement pages, and a preview of another volume, are left out, and so is a picture the book shows three times or more (the divider pages between episodes, say).
- **Otherwise the book is one chapter,** named after the file: when its contents name no chapters, or list every page.
- **The pages** are its pictures, in the book's reading order. A text page with no picture (a contents list, say) has nothing to import.
- **Left out, saying why** (in the import list, or when the file is dropped): an EPUB locked with DRM, a novel (pages of text, not pictures), and a file that isn't an EPUB. Only DRM-free EPUBs can be read, such as ones you make yourself (with Calibre or Kindle Comic Converter, say) or ones a store sells without DRM. One that only its store's own app opens can't be.
- **Each chapter remembers its part of the file,** so importing the folder again marks them already imported, and the Watched folder doesn't add them twice, even after one is renamed.
- **Good to know:** tested on made-up EPUBs (EPUB 2 and 3, and the different ways pages and contents are written) and on one real volume, Give My Regards to Black Jack 1 (the sample's source, an EPUB 2 from Calibre): its seven episodes, the cover with the first, and its contents page and twelve divider pages left out. Contents entries are recognised by their English names.

## AniList

AniList is a source for series' details only, with no chapters, from [AniList's public API](https://docs.anilist.co) (no account or key).

- **What it searches:** comics, manga, manhwa and manhua, but not light novels.
- **Characters:** up to 100 per series, main ones first. Each comes with its name, other names (including its name in the original language), gender, role, a picture, and a description: the first paragraph of AniList's, without spoilers or lines like "Age: 17".
- **How complete it is:** AniList is written by volunteers, so older or less-read series can be thin. Give My Regards to Black Jack lists one character; Solo Leveling lists 100.
- **AniList's terms:** the API is free for non-commercial use, and it allows about 30 to 90 requests a minute. A search and a series' characters take a few.

## Kitsu

Kitsu is a source for series' details and characters, with no chapters, from [Kitsu's public API](https://kitsu.docs.apiary.io) (no account or key). Much of its character data came from MyAnimeList, so it stands in for it: Jikan, the public API that read MyAnimeList (whose own API has no characters), shut down on 1 October 2026.

- **What it searches:** comics of every kind (manga, manhwa, manhua, one-shots), but not novels.
- **Characters:** up to 100 per series, main ones first, then supporting. Each comes with its name, other names (its Japanese name, and nicknames, which can give away later chapters, such as Griffith's "Femto"), role, a picture, and a description: the first paragraph of Kitsu's, without lines like "Age: 17". Kitsu has no genders. Its descriptions mark no spoilers, so look them over.
- **How complete it is:** thorough for older and well-known Japanese manga (Berserk lists 70, One Punch Man 75, Jujutsu Kaisen 27), and empty for most series since about 2019 and for the webtoons tried (Solo Leveling, Tower of God, Omniscient Reader, SPY×FAMILY, Frieren). AniList is the better first choice for those.

## MangaUpdates

MangaUpdates is a source for series' details only, with no chapters and no characters, from [MangaUpdates' public API](https://api.mangaupdates.com) (no account or key).

- **What it's for:** it lists nearly every series that has been scanlated, under all its names, so Find the series finds many that AniList doesn't have. Picking one names the project and sets its kind (Manga as manga, Manhwa and Manhua as webtoon, the rest as comic). Its characters still come from the scan, or from AniList when AniList has the series.
- **What it searches:** comics of every kind, by any of their titles; novels and drama CDs are left out.
- **MangaUpdates' terms:** its acceptable use policy asks for credit, which Find the series gives by naming each result's source, and for spacing and caching requests: the plugin waits a second between them and keeps answers for an hour.
- **Its characters:** none. Pick the series from AniList or Kitsu to get them, when either lists it.

## How plugins are made

This part is for people adding to Recap Studio's plugin list. A plugin that adds features is a folder named after its id:

| File | What it is |
|---|---|
| `plugin.json` | Required: `{"id", "name", "version", "api": 1, "summary"}`. `api` is the plugin version it's written for; an app that gives an older one refuses it with a readable message. |
| `__init__.py` | Optional: `setup(plugin)`, called once as the app starts, registers what it adds (below). |
| `web\plugin.js`, `web\plugin.css` | Optional: loaded by the page after the app's own script, with `window.RecapStudio` (below). Other files in `web\` are served beside them. |

**What `setup(plugin)` is given**

| | |
|---|---|
| `plugin.router` | A FastAPI router, served under `/api/plugins/<id>/`. `PUT` and `DELETE` on `/api/plugins/<id>` itself are the app's (switching the plugin on or off, and removing it), so give those routes a path of their own. |
| `plugin.step(name, label, run)` | A step of its own, `<id>.<name>`, run on its own as a job like the extra steps: `run(job)`, with `job["project"]` the project's id. |
| `plugin.on(event, function)` | Called with keyword arguments: `project_created` (`project`), `job_done` (`job`, whose `status` is `done`, `error` or `cancelled`), `video_rendered` (`project`, `parts`: the video files, `shorts`), `site_check` (`host`, `url`, `source`, `refused`: a site answered a source with its check for a person, such as Cloudflare's, instead of its page; `refused`, it had a pass and didn't take it; Recap Studio 0.2.4 or later). A failing handler is logged and passed over. |
| `plugin.site_pass(domain, cookies, user_agent, expires=None)` | A site's pass, got in a window where the member passed its check: source plugins' requests to `domain` (and the sites under it) and the app's picture downloads from it carry its `cookies` (`{name: value}`) and that browser name until `expires` (a time; `None`, until the app closes). `plugin.forget_site_pass(domain)` takes it back. Recap Studio 0.2.4 or later. |
| `plugin.every(seconds, function)` | `function()` again and again, that many seconds apart, on a thread of its own, for as long as the app runs. A failure is logged and it runs again next time. |
| `plugin.make_recap(project_id)` | Starts Make the recap for a project (what isn't done yet) and gives its job. |
| `plugin.run(project_id, name)` | Starts one of its own steps for a project, as a job of its own, and gives the job. |
| `plugin.job(project_id)` | The project's latest job (`id`, `status`, `step`, `message`, `progress`, `pause_reason`), or `None`. |
| `plugin.project_setting(name, default)` | A setting each project keeps, `<id>.<name>`: offered to New project (its page script sets it in `state.settings`), shown in the project's panel (`addProjectSetting`), carried in project files. |
| `plugin.settings_filter(function)` | `function(settings)` gives what it changes in a project's settings (`{key: value}`, or `None`), app-wide ones too, such as the voice. Applied each time a project is loaded, and never saved into it. |
| `plugin.script_instructions(function)` | `function(settings)` gives more instructions for the narration's writer (`""` for none), added before the answer's format. |
| `plugin.title_instructions(function)` | The same for the YouTube title and thumbnail's writer. |
| `plugin.language(code, name, names=None, reader=None, ready=None, fix=None)` | A language a comic can be in, read and then translated into English: `names`, how its names are written; `reader()`, RapidOCR's arguments for its own models (`None`: the built-in reader; its check for upside-down lines is off, as for the app's own readers, unless they say `"use_cls": True`); `ready(job)`, run before its text is read, to download them; `fix(text)`, each bubble's text as read, with what its reader always gets wrong put right. |
| `plugin.scenes(function)` | `function(project, chapter, items)` gives the chapter's scenes to render, changed (order, length, what's shown), or `None` to leave them. Each item is a scene (`{"type": "scene", "images", "audio", "narration"}`) or a webtoon strip. Also used by Export for editors. |
| `plugin.overlay(function)` | `function(settings)` gives a picture to lay over every frame, or `None`: `{"image": a file (PNG with transparency, or any picture), "where": "top-left", "top-right", "bottom-left" or "bottom-right", "width": a share of the frame's width (0.12), "margin" (0.03), "opacity" (1)}`. It's part of each chapter piece's fingerprint, so changing it renders the chapters again. |
| `plugin.file_type(ext, name, chapters, pages)` | A kind of file chapters are imported from (`".epub"`), wherever the app imports them: Import folder, files dropped on a project, and so the Watched folder. `chapters(path)` gives `[{"name", "pages"}]`, one entry for each chapter in the file (a single entry with `"name": None` is named after the file), `pages` being strings of its own (its pictures' names in it, say). Raising `ValueError` leaves the file out, with its message as the reason shown. `pages(path, pages)` yields `(name, bytes)`, each page's picture, in order. Pictures, `.zip`, `.cbz` and a type another plugin reads can't be taken. |
| `plugin.data_dir` | `data\plugin-data\<id>`, for its own files. |
| `plugin.id`, `plugin.name`, `plugin.version`, `plugin.folder` | |
| `store.update(pid, lambda p: p.setdefault("posted", {}).update({"YouTube": when}))` | A plugin that posts a project's video says so in the project's `posted` (the service's name, and when), and the library's line reads "Video made · posted to YouTube and TikTok". Post to YouTube and Post to TikTok do this. |

Anything else a plugin needs, it imports from the app (`from recap import store, importer`). Those can change between versions, so the list's plugins are tested with each release.

**What the page script is given (`window.RecapStudio`)**

| | |
|---|---|
| `api(path, opts)`, `el(tag, attrs, ...children)`, `ask`, `notify`, `plural`, `showTab(name)` | The app's own helpers. |
| `searchSources(keys, query, got, {signal})` | One search in several sources (their `key`s from `/api/sources`), `got` called with each one's answer as soon as it comes: `{key, items, more}`, or `{key, error}` (a site that wants its check is offered to Site check, as `api` does). It's one request for them all; it's done when every source has answered, and an `AbortController`'s `signal` stops it. Recap Studio 0.2.6 or later. |
| `current()`, `reload()` | The open project, and opening it again after the plugin changed it. |
| `on(event, function)` | `new-project-open` (`{name, series}`: `series` is the one `newProject` was given, or `null`), `new-project-page` (`{page, body, state}`: add to `body`; `state.name`, `state.kind`, `state.setName()`, `state.setKind()`, `state.redraw()`), `project-created` (`{project}`, awaited before the project opens), `project-opened` (`{project}`), `site-check` (`{host, url, source, refused, message}`: a site answered a source with its check for a person instead of its page, from a call the page made or a Getting chapters job; Recap Studio 0.2.4 or later). |
| `addButton(where, label, onclick, {title, status})` | A button at the Characters stage (`"characters"`), beside Get chapters from a site (`"chapters"`), with the finished video's buttons at the Video stage (`"video"`), with the posting services at Publish (`"publish"`: Post to YouTube and Post to TikTok go there; Recap Studio 0.5.0 or later, so check `RecapStudio.places.includes("publish")` first and fall back to `"video"`), beside Make the Shorts (`"shorts"`, shown once there are Shorts; check `places` the same way), or in the rail's Automation section (`"sidebar"`, for what's about every project). A rail button has a status chip at its right: `status` to start with, and the button's `setStatus(text, tone)` later (`tone`: `""`, `"ok"`, `"warn"` or `"on"`; Recap Studio 0.5.0 or later, so check `button.setStatus` first). |
| `addNewProjectPage({id, title, render})` | A section of its own at the end of the New project page (the dialog shows every section at once, with what you get and Create the project beside them). `render({body, state})` draws it; the plugin keeps the choices and applies them on `project-created`. |
| `pickFolder(start)` | A folder from the window's folder picker (typed, in a browser). |
| `newProject({name, kind, series})` | New project, as the rail's **＋ New project** opens it: named, set to a kind of comic (`"manga"`, `"webtoon"`, `"comic"`), and for a series a site lists (`{url, title, cover, summary, kind, year}`; Find the series picks it when one of your sources is for that site). Recap Studio 0.2.2 or later. |
| `getChapters({titles, auto})` | Get chapters from a site, for the open project, searching all the member's sources that can for a series: by its first titles in turn (up to three) until a search finds something. A series called exactly the title searched (else another of `titles`), in one source only, opens to choose its chapters; with `auto`, they're all got without asking. Recap Studio 0.2.3 or later. |
| `setNewProjectBox({placeholder, button, title, label})` | Kept for older plugins: the rail has one New project button now, and `title` is its tooltip; `placeholder`, `button` and `label` are taken but not shown (a plugin that searches draws its search in the New project dialog, `new-project-page`). |
| `addSettings(title, render)` | A section of its own in Settings; `render(box)` runs each time Settings is drawn. |
| `addLibraryPanel(title, render, {status})` | A panel of its own on the home page, in a row under the projects (for what's about every project: Autopilot's next flight, the Overnight queue's list). `render(box)` draws into it now and each time the library's projects are loaded again, and the plugin can draw into `box` whenever its own state changes. It returns `{box, setStatus}`; `setStatus(text, tone)` is the chip at the title's right. Recap Studio 0.5.0 or later (check `RecapStudio.addLibraryPanel` first). |
| `openSettings(name)` | Settings, open at a section: one of the app's own by its name (`"Sources"`) or a plugin's (its `addSettings` title). Recap Studio 0.5.0 or later. |
| `addProjectSetting({key, label, options, hint})` | A choice in the project's settings panel (a Plugins section, shown on every stage) for a setting registered with `plugin.project_setting`: `options` is `[[value, text]]`. Saved as soon as it changes, like the rest. |
| `addLanguage(code, name)` | A comic language registered with `plugin.language`, offered in New project and the Chapters stage's panel. |

**The kit** (Recap Studio 0.5.0 or later): the classes a page script builds its sections and windows from, so they look like the app's own (style.css, "the plugins' kit"). A plugin's Settings section (`addSettings`) is laid out as a column with the app's own gaps; put its parts in cards, one under another, with the section's one-line explanation as a `.hint` above them. The list's plugins are all built this way.

| | |
|---|---|
| `section.pk-card`, an `h3` first | A card: its title, with a `.side-chip` in the title (`ok`, `on`, `warn`, or none) for where it stands. `.pk-cards` lays several side by side as the room allows (the intro and the outro); `.pk-cols` holding two `.pk-col` is two columns of stacked cards, for a window. |
| `.pk-status` | A line with a dot (`.pk-dot`, with `ok`, `on`, `warn` or `bad`) and its words: connected or not, what it's doing. |
| `label.pk-field` | A small label over its control; `.pk-fields` puts several on a row (Category, Tags). |
| `label.pk-line` | The words with the control beside them: a time, a select, a number (`.pk-num`). |
| `.pk-row` | An input that takes the room, with buttons beside it (a folder and Choose…). `.pk-ticks`: checks on a row. `.pk-actions`: a row of buttons. |
| `.pk-grid` | Words at the left and a control at the right, lined up down the card (a number and its unit in a `.pk-amount`); `.pk-grid.fill` for short words and a control that takes the room. |
| `.pk-pills` of `label.pk-pill` | Choices as toggles (a radio or checkbox inside; `.on` when picked, `.off` when not allowed, `.quiet` hides the box and lets the colour say it). In New project, use the dialog's own `.np-pills` instead. |
| `.pk-list` of `.pk-item` | A list in a box: each item's words in a `.pk-main` (a `.pk-n` number, a `b` name), its state at the right in a `.pk-state` (`ok`, `on`, `warn`, `bad`), a `.pk-note` under it, buttons in a `.pk-tools`; `.dim` for one not picked. `.pk-empty` for the words when there's nothing to list. |
| `.pk-log` | Lines of when (`.pk-at`), who (`b`) and what. |
| `.pk-steps` | Numbered steps to follow at a service, with `code` for what to copy. `.pk-mono` for a path. `.pk-preview` for a picture on a checkerboard. |
| `.src-modes.pk-views` | A window's views (Flight, Settings) as the app's segmented control: buttons, `.on` for the one shown. `.details-adv` folds a part away under its `summary`. |

A window is a `dialog.wide-dialog` holding a `form.import-form` (`novalidate`, so Close always closes) with a `.setup-head`, a `.setup-body` and the buttons in an `.import-actions` (Close first, `formnovalidate`, then a `.grow` span, then the plugin's own).

**Where plugins load from**
- The app's own `plugins\` folder: Full Suite's.
- `data\plugins\<id>\`: those installed from the list.
- When both places have one, the newer version is used.
- A plugin that fails to start is listed in Settings → Manage plugins with its error, and the app runs without it.

**In the list:** a plugin that adds features goes in as `{"id", "kind": "feature", "name", "version", "api", "file", "sha256", "summary"}`, where `file` is a zip of the plugin's folder (its files at the zip's top). The plugin list's `tools/build.py` zips each one and writes `index.json` with the checksums.

**If its setup fails partway**, everything it registered is taken back (its steps, hooks, settings and languages), and it's listed in Settings → Manage plugins with its error.

**Tests:** the plugin list's own (`tests/run.py` in its repository) run each plugin against a Recap Studio checkout, on scratch data. The app's tests (`tests/run.py` here) cover the hooks themselves, with a test plugin.
