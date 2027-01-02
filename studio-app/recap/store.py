"""Project storage: one folder per project, named after it, with a project.json file. Where everything lives
(settings, add-ons, models, projects) is in paths.py."""
import copy
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import paths, scenes

ROOT = paths.APP           # the app's own folder (read-only when installed in Program Files)
DATA_ROOT = paths.DATA     # settings, API keys, logs
ADDONS_DIR = paths.ADDONS  # the optional downloads (text reading, character scan, Magi, ...)
log = logging.getLogger("recap.store")

DEFAULT_SETTINGS = {
    # panel detection
    "layout": "auto",                # "auto", "webtoon" (one long strip) or "pages" (comic/manga pages)
    "reading_direction": "ltr",      # "ltr" (western/webtoon) or "rtl" (manga)
    # the comic's language (ocr.LANGUAGES): "en", or "ko", "zh", "ja" for a raw comic, read in that language
    # and translated into English by the script writer (translate.py)
    "language": "en",
    "min_panel_frac": 0.08,          # smallest panel side, as a fraction of page width
    "webtoon_video": "scroll",       # webtoon chapters: "scroll" the whole strip, or show "scenes" one by one
    "group_scenes": True,            # webtoons: a conversation in one scene, bare speech bubbles left out (grouping.py)
    "leave_out_credits": True,       # leave out the scan group's credits, notices and ads at chapters' ends (credits.py)
    # and before the script, "review" the kinds found (it waits: pipeline._credits_hold) or "trust" them
    "credits_review": "review",
    # YouTube-safe: milder sex scenes in the script (script.YOUTUBE) and black boxes over nudity in the video (cover.py)
    "youtube_safe": False,
    # Make the recap, before the script (pipeline.run_characters): scan a project never scanned for its characters,
    # in its "first" five chapters to write or "all", and have the writer suggest names, then "review" them (it
    # waits) or "trust" them (added as suggested)
    "find_characters": True,
    "characters_chapters": "every",
    "characters_review": "review",
    # and after it, a YouTube title and thumbnail (youtube.py), then the thumbnail redrawn by an image model
    "suggest_title": True,
    "redraw_thumbnail": False,
    # the whole story sent, and a second request that edits the first's draft (youtube.suggest)
    "deep_research": True,
    # the thumbnail's corners: the chapters the video covers, and a few words of the user's own (youtube.badges)
    "thumb_chapters": True,
    "thumb_note": "",
    # the video's chapter timestamps in its YouTube description
    "youtube_chapters": False,
    # stages unticked in the project's Chapters panel that Make the recap skips (One step still runs them)
    "skip_steps": [],
    # script
    "ollama_url": "http://localhost:11434",
    "ollama_model": "",
    "use_vision": True,
    "panels_per_batch": 6,
    "temperature": 0.7,
    # "ollama" (local) or an online service writing a whole chapter per request: "claude" (Anthropic),
    # "openrouter", "gemini" (Google), "deepseek", "groq" or "mistral" (see cloud.py); or "claude_code": Claude
    # Code's agents on the user's Claude plan, one per chapter (claude_code.py)
    "llm_provider": "ollama",
    "claude_model": "claude-haiku-5-5",
    "claude_code_model": "opus",     # Claude Code's name for the model: "opus" or "sonnet"
    "claude_code_workers": 4,        # chapters Claude Code's agents work on at once
    # "antigravity": Google's agy command line on the user's Google AI plan, one agent per chapter (claude_code.py)
    "antigravity_model": "",         # an id `agy models` lists ("gemini-4-neon-high", "claude-opus-5-5-high"); "": agy's default
    "antigravity_workers": 4,        # chapters Antigravity's agents work on at once
    # "grok": xAI's Grok Build command line on the user's Grok plan, one agent per chapter (claude_code.py)
    "grok_model": "",                # an id `grok models` lists ("grok-4.7", "grok-4.7-build-fast"); "": grok's default
    "grok_workers": 4,               # chapters Grok's agents work on at once
    # "devin": Cognition's devin command line on the user's Devin plan, one agent per chapter (claude_code.py)
    "devin_model": "swe-2-1-medium",  # verified: sees the pages and free on the free plan; the picker lists all
    "devin_workers": 2,              # chapters Devin's agents work on at once (each costs the plan's credits)
    "openrouter_model": "",          # chosen from OpenRouter's list (e.g. "google/gemini-3.8-flash")
    "gemini_model": "gemini-3.8-flash",
    "deepseek_model": "deepseek-flash",
    "groq_model": "qwen/qwen3.8-27b",
    "mistral_model": "mistral-medium-latest",
    # a busy cloud writer (pipeline._script_cloud): True waits and tries the chosen model again;
    # False switches to the provider's busy_fallbacks models (cloud.PROVIDERS) before waiting
    "cloud_model_only": True,
    # the helper tasks — the YouTube title, tags and description, naming the scanned characters and
    # translating the text (naming._ask): "" asks the script writer; another writer ("ollama", "claude" or
    # a cloud.py provider) answers them instead, on helper_model or its provider's own model when empty
    "helper_provider": "",
    "helper_model": "",
    # the YouTube packaging request (Publish's title, thumbnail and Search packaging, asked in one):
    # "" asks the helper tasks' writer above (or the script writer when that's unset too); another writer
    # answers it instead, on seo_model or its provider's own model when empty — for a model kept only for this
    "seo_provider": "",
    "seo_model": "",
    # the copyright note every YouTube description ends with (youtube.disclaimer): "" uses the built-in
    # fair-use note; the Post to YouTube plugin's settings box edits this
    "youtube_disclaimer": "",
    # Redraw with AI (youtube.REDRAW): "" (off), "gemini" or "openrouter", on that service's key; and its model
    # ("" for the service's default)
    "redraw_provider": "",
    "redraw_model": "",
    # narration prompt (see DEFAULT_PROMPT), a free-form note for the next run, and the language the
    # narration is written in (empty: English); pick a voice that speaks it in Settings → Voice
    "note": "",
    "narration_language": "Hindi",
    # how much the writer tells a chapter: "full" as it comes, "short" terser, "tight" the turns
    # and stakes only (script.LENGTH, asked for in the prompt; applies to chapters written after)
    "script_length": "full",
    # voice: "chatterbox" (the default: a clone of a voice sample or the built-in voice, in this process — see
    # chatterbox.py), "edge" (Microsoft Edge's online voices) or "elevenlabs" (online_voices.py covers the
    # online ones)
    "voice_provider": "chatterbox",
    # the voice check (pipeline.run_voicecheck): how many more takes a line that doesn't match its script gets
    "voice_check_tries": 2,
    "edge_voice": "hi-IN-SwaraNeural",
    "elevenlabs_voice": "",          # a voice id from the key's voice list
    "elevenlabs_model": "eleven_multilingual_v2",
    "chatterbox_voice": "(built-in voice)",  # a sample in the voices folder (paths.VOICES), or the built-in voice
    "chatterbox_language": "hi",     # the Chatterbox language code the narration is read in
    "speed": 1.0,
    # video
    "orientation": "landscape",      # "landscape" or "portrait"
    "resolution": 1080,              # 1080, 720, 480 or 360: the short side (1080 -> 1920x1080 or 1080x1920)
    "fps": 30,
    # "auto": webtoon chapters scroll when the project's webtoon_video says so, other scenes pan and
    # zoom (unless motion is off); "motion": every scene on its own with pan and zoom; "stills": no movement
    "video_style": "auto",
    # one video, or a new one every N chapters ("chapters") or at most N hours each ("hours")
    "video_split": "none",
    "video_split_chapters": 20,
    "video_split_hours": 11,         # YouTube takes up to 12 hours per video
    "editor_export": "resolve",      # Export for editors: "resolve" (keyframes) or "baked" (rendered clips)
    # transitions in the Resolve export: "dissolve" (like the video), "slide", "push", "blur" (Blur Dissolve),
    # "smooth" (Smooth Cut) or "mixed" (see editors.RESOLVE_TRANSITIONS)
    "editor_transition": "dissolve",
    "min_panel_seconds": 2.0,
    "pad_seconds": 0.35,
    "transition_seconds": 0.4,
    # each chapter's video opens with a title card (the series' and the chapter's names, video.IntroSegment)
    "intro_card": True,
    # the video opens with a spoken hook first: a few seconds' tease of the series, written once by the
    # writer in the narration's language (pipeline._video_hook, hook.py)
    "hook_intro": True,
    # a move put on every scene's shot (Clip.placement): "auto" punches where a hit or loud beat is heard,
    # "none" leaves all still, or one of "impact", "zoom", "shake", "flash", "cinematic" (a camera that cuts
    # every 1.6 s, see video.CINE_*) on every scene
    "panel_effect": "auto",
    # the change between scenes (fx.py): "fade" a crossfade, "mixed" ripple, whip, slice and dots in turn, or one
    # of "ripple", "whip", "slice", "dots" on every change; those last at least 0.3 s
    "transition_style": "fade",
    # a look drawn over every frame (fx.look): "none", "bw" (black and white), "rain" or "bw_rain"
    "scene_look": "none",
    # what happens on this PC when a render finishes: "" nothing, "open" plays the video, "folder" opens output
    "video_done": "",
    "motion": True,
    # scenes that zoom aim at "center", or at the "subject" found by the optional U2-Net-p add-on (focus.py)
    "motion_focus": "center",
    "remove_text": False,            # paint the text in speech bubbles and captions out of the pictures (textless.py)
    # cut the page's flat margins off a scene's pictures, so the art fills the view (trim.py); only the
    # video's copies are cut — the originals keep their margins for reading and writing
    "trim_margins": True,
    # a scene's picture covers the whole frame, cropped past its edges (tall or wide ones are panned
    # through instead); off, it fits inside the frame over a blurred backdrop (Clip)
    "frame_fill": False,
    # with frame_fill: the missing sides are painted instead of cropped (outpaint.py, the LaMa
    # add-on); without the model it falls back to cropping
    "frame_expand": False,
    # a picture too tall for the frame: "pan" scrolls through it, "crop" shows one part
    # (tall_crop: "top", "middle" or "bottom"), "split" cuts it into pieces shown in turn
    # (tall.py); tall_picks overrides per panel ({"file": "pan"|"split"|a part|0-100})
    "tall_mode": "pan",
    "tall_crop": "top",
    "tall_picks": {},
    # the script writer's "show this part" boxes (pipeline._api_chapter): the files whose tall_picks it
    # chose, kept listed until you confirm or redraw them (tallBadge's "kept: AI", decidedTall)
    "ai_picks": [],
    # a part drawn on a picture and kept whole while the outpainter fills its sides to the
    # frame's shape (outpaint.py): {"file": [left, top, right, bottom] fractions}; expand_fill
    # chooses the fill: "lama" paints the surroundings, "blur" stretches the picture's own colours
    "expand_picks": {},
    "expand_fill": "lama",
    # the sides behind a picture fitted inside the frame (Clip): "blur" is its zoomed, dimmed
    # copy, "video" plays the project's backdrop file behind it instead (video.backdrop_file);
    # backdrop_alpha is how bright the sides are, 0.05–1 — the blur or the video, dimmed alike
    "backdrop_style": "blur",
    "backdrop_alpha": 0.85,
    # a translated comic: put the English in the pictures in place of the original text (typeset.py)
    "typeset": False,
    # redraw the pictures in an anime look (anime.py, the optional AnimeGANv2 add-on): "" keeps them as
    # they are, else the style's name (anime.STYLES)
    "anime_style": "",
    # background music under the narration: the project's own tracks (music.py), each evened out in loudness,
    # then at this volume (1.0: about as loud as the narration)
    "background_music": False,
    "music_volume": 0.25,
    # captions drawn into the video, a few words at a time (captions.py): "off", "classic", "box" or "minimal",
    # the colour of the word being said (captions.COLORS) and the letters (captions.FONTS)
    "captions": "off",
    "captions_color": "yellow",
    "captions_font": "Arial Black",
    # Shorts of at most this many seconds made with the video (0: only when asked for, in the Shorts tab), always in
    # portrait whatever the video is (pipeline._make_shorts), cut at pauses between lines, each with "Part N" at the
    # top when shorts_label. shorts_sound: "full", or "silent" to post them with a song added in the Shorts app
    "shorts": 0,
    "shorts_label": True,
    "shorts_sound": "full",
    # run text reading on the NVIDIA GPU when available (falls back to the CPU)
    "use_gpu": True,
    "parallel_workers": 0,           # panels / lines worked on at once; 0 = automatic
    "video_encoder": "auto",         # "auto": NVIDIA's encoder when ffmpeg and the card have it, else the CPU; "cpu"
    "video_workers": 0,              # processes drawing video frames at once; 0 = automatic
    # optional Magi v2 add-on: guess who says each line while reading text (see magi.py)
    "use_magi": False,
    # read text with RapidOCR's English model when it has been downloaded (see ocr.py)
    "ocr_english": True,
    # first-run setup finished (or skipped); Settings → Run setup again opens it any time
    "setup_done": False,
    # updates (updates.py): ask GitHub for a newer release when the app starts; a release you chose to skip
    "check_updates": True,
    "skip_version": "",
    # where projects are saved; empty: the default (paths.DEFAULT_PROJECTS)
    "projects_dir": "",
    # sources (sources.py): plugin lists added, gallery-dl's program (empty: found on PATH), the Suwayomi server
    "plugin_repos": [], "gallery_dl_path": "", "suwayomi_url": "http://127.0.0.1:4567",
    "check_new_chapters": False,  # look for each project's new chapters when the app starts
    # the window's look (Settings → Look): "system" (light or dark as the system is), "light" or "dark"
    "theme": "system",
}

# App-wide settings, shared by every project (data/settings.json): who writes the
# script, the voice and the video format. Everything else is per project.
GLOBAL_KEYS = {
    "llm_provider", "claude_model", "claude_code_model", "claude_code_workers", "antigravity_model",
    "antigravity_workers", "grok_model", "grok_workers", "devin_model", "devin_workers", "ollama_url", "ollama_model",
    "use_vision", "panels_per_batch",
    "temperature", "voice_provider", "edge_voice", "elevenlabs_voice", "elevenlabs_model", "speed",
    "chatterbox_voice", "chatterbox_language",
    "narration_language",
    "use_gpu", "parallel_workers", "use_magi", "ocr_english", "video_encoder", "video_workers",
    "openrouter_model", "gemini_model", "deepseek_model", "groq_model", "mistral_model", "setup_done",
    "cloud_model_only",
    "helper_provider", "helper_model", "seo_provider", "seo_model", "youtube_disclaimer",
    "redraw_provider", "redraw_model",
    "check_updates", "skip_version", "projects_dir",
    "plugin_repos", "gallery_dl_path", "suwayomi_url", "check_new_chapters", "theme",
}
# How each project's video looks: chosen when it's created (New project), changed in its Video stage's panel.
# App-wide until 0.1.1 (move_video_settings copies those choices into the projects).
VIDEO_KEYS = (
    "orientation", "resolution", "fps", "video_style", "motion", "motion_focus", "remove_text", "trim_margins",
    "frame_fill", "frame_expand", "expand_fill", "tall_mode", "tall_crop", "min_panel_seconds",
    "webtoon_video", "backdrop_style", "backdrop_alpha", "intro_card", "hook_intro", "panel_effect", "video_done",
    "pad_seconds", "transition_seconds", "transition_style", "scene_look",
    "video_split", "video_split_chapters", "video_split_hours", "editor_export",
    "editor_transition", "background_music", "music_volume", "typeset", "captions", "captions_color", "captions_font",
    "anime_style",
    "shorts", "shorts_label", "shorts_sound",
)
# what the New project dialog sets, besides those
NEW_PROJECT_KEYS = set(VIDEO_KEYS) | {"layout", "reading_direction", "language", "webtoon_video", "youtube_safe", "find_characters",
                                     "characters_chapters", "characters_review", "suggest_title", "redraw_thumbnail",
                                     "persona"}
GLOBAL_FILE = DATA_ROOT / "settings.json"

DEFAULT_PROMPT = {
    "persona": (
        "You narrate recap videos of comics, manga and webtoons. Your voice is warm, clear and "
        "lightly playful, with a quiet sense of drama, like a friend retelling a story they loved. "
        "You keep the audience oriented: who is acting, what they want, what pressure they are "
        "under, and what just changed. You make the turning points land."
    ),
    "rules": [
        "Write in third person, past tense.",
        "Retell dialogue in your own words. Never quote it or use quotation marks.",
        "Describe only what the panels and their text show. Do not invent events, names or motives.",
        "If the images and the text seem to disagree, trust the images for what physically happens "
        "and the text for what characters think, feel or want.",
        "Use names from the character list when you recognize a character. Otherwise describe "
        "them briefly, for example 'the tall stranger'.",
        "Write numbers as words, for example 'twenty-three' instead of '23', so the voice reads them correctly.",
        "Never mention panels, pages, images, speech bubbles or sound effects — sounds drawn into "
        "the art are not events; the action carries them or they are left out.",
        "Action scenes are told as the exchange, not blow by blow: who is pressing, what lands, "
        "what changes — never one line per swing.",
        "When the story repeats a beat — back-to-back wins, a montage — fold the run into one or "
        "two lines, never the same sentence re-said.",
        "Write a line for every scene, even a silent one with no text: say what the picture shows "
        "and what it means for the story.",
        "Write the way a storyteller speaks aloud, not a written summary: short sentences, "
        "everyday words a listener already knows, and a comma wherever a speaker would pause "
        "or breathe.",
    ],
    "styles": [
        "Keep each panel's narration to one or two sentences.",
        "Focus on what drives the characters: their goals, what is at stake, and their inner conflicts.",
        "Fold small actions into one flowing sentence instead of narrating every step.",
        "Vary how sentences start, and use pronouns instead of repeating names.",
        "Link panels with natural transitions. When the story moves to another place or time, "
        "bridge it, for example with 'Meanwhile' or 'Later that night'.",
        "Keep each character's personality consistent from scene to scene.",
        "Let tension and emotion come through in the wording instead of stating them outright.",
        "When a chapter ends, close on its strongest moment of tension.",
    ],
}
DEFAULT_SETTINGS.update(DEFAULT_PROMPT)

# the same prompt in Hindi, as a natural Hinglish manhwa explainer (the user's own engine brief): used
# when the narration language is Hindi or Hinglish and the project's persona/rules/styles are still the
# defaults — custom edits are kept
HINDI_PROMPT = {
    "persona": (
        "You are an experienced Indian YouTube manhwa explainer and recap storyteller — not a Hindi "
        "novelist, literature writer, audiobook narrator or textbook author. You sit in front of a "
        "microphone explaining an exciting manhwa chapter to a friend who has never read it: natural, "
        "conversational, entertaining, easy to understand on the first listen, and cinematic when the "
        "scene demands it."
    ),
    "rules": [
        "Write in natural Indian Hindi mixed with everyday English (Hinglish): normal Hindi sentences in "
        "Devanagari, and commonly used English terminology in English letters — power, fight, boss, "
        "training, mission, revenge, situation, finally, attack, level, system, skill, plan, problem, "
        "family — the way Indian YouTubers actually talk. Never formal, literary or textbook Hindi, and "
        "don't force English into every sentence either. Example: 'लेकिन तभी उसे एहसास होता है कि उसकी "
        "असली power अभी तक unlock ही नहीं हुई है।'",
        "Write in third person, past tense.",
        "Describe only what the panels and their text show. Never invent scenes, change the order of "
        "events, invent character relationships, backstories, names, powers or dialogue, reveal future "
        "events early, or confuse who is who. If something is unclear, narrate only what is supported.",
        "If the images and the text seem to disagree, trust the images for what physically happens "
        "and the text for what characters think, feel or want.",
        "Retell dialogue and thoughts in natural spoken Hinglish, keeping each character's personality — "
        "a villain, a hero, an arrogant and a comic character should not sound the same. Prefer indirect "
        "narration when it sounds more natural, never use quotation marks, and don't turn the whole "
        "narration into dialogue.",
        "Explain every scene in order: where it happens, who is there, what the characters do, the "
        "important reactions and why it matters — combine related panels into one meaningful sequence "
        "instead of describing each mechanically. Never mention panels, pages, images or speech bubbles, "
        "and never say 'we see that' or 'here it is shown': narrate what is happening.",
        "Action scenes stay energetic and clear: who attacks first, how the opponent reacts, what "
        "technique is used, what damage it does and how the situation changes — 'सीधा उसके ऊपर टूट "
        "पड़ता है।', 'सामने वाले को संभलने तक का मौका नहीं मिलता।' No invented attacks or abilities. "
        "Tell an exchange as one flowing account — who's pressing, the turning blow, what changed — "
        "never a swing-by-swing report where every strike gets its own 'उसने हमला किया' line.",
        "Sounds drawn into the art as effect words (फ्विश, क्रर्क, धड़ाम, टंग, डिंग, क्लैंग) are not "
        "events: never open a line with one or build a sentence around one — the action carries them "
        "or they are left out.",
        "A scene that's only a look, a pause or a reaction still has a point: say what it means for "
        "the story — what was seen, why it matters, the dread or relief behind it — never a bare "
        "'थियो ने मुड़कर देखा' or 'वो खड़ा रहा' line that tells nothing.",
        "When the story repeats a beat — back-to-back sparring wins, a training montage, repeated "
        "system notifications — fold the run into one or two lines ('एक-एक करके सात ट्रेनी धूल चटा "
        "गए, और हर जीत के साथ उसका लक चढ़ता गया'), never the same sentence re-said.",
        "Build curiosity from the story's real events — reveals, reactions, unanswered questions, "
        "danger, betrayals, unexpected consequences — never fake suspense, artificial cliffhangers "
        "after every paragraph, or reveals of what hasn't happened yet.",
        "Add occasional natural humour where the situation allows — funny misunderstandings, arrogant "
        "characters embarrassed, unexpected reactions, irony — never in serious or emotional scenes, "
        "and no forced jokes, memes or excessive slang.",
        "Show emotions through visible reactions and story context, with real emotional depth when the "
        "scene deserves it — not every scene overly dramatic.",
        "Explain world-building (cultivation, murim, mana, ranks, skills, dungeons, regression and the "
        "like) in simple conversational Hinglish, briefly when it first matters, with consistent "
        "terminology — never inventing lore or technical detail.",
        "Use names from the character list when you recognize a character. Otherwise describe "
        "them briefly, for example 'the tall stranger'.",
        "Write numbers as words, for example 'पच्चीस' instead of '25', so the voice reads them correctly.",
        "Open each chapter on an interesting event, mystery, character situation or development — never "
        "a generic 'hello friends' greeting.",
        "Write a line for every scene, even a silent one with no text: say what the picture shows "
        "and what it means for the story.",
        "Write only what is spoken aloud — no bold, italic or [scene] headings; everyday words, and a "
        "comma wherever a speaker would pause or breathe.",
    ],
    "styles": [
        "Mix short and medium sentences; never extremely long ones, repeated explanations, filler, "
        "repeated character introductions, or the same information said twice.",
        "Sound like an entertaining creator talking to viewers: conversational asides like 'लेकिन भाई, "
        "यहां कहानी में एक twist आता है।' come naturally where they fit — never the same expressions "
        "throughout, and never opening paragraphs again and again with 'तो गाइस', 'इसके बाद', 'लेकिन तभी'.",
        "One or two sentences of information per panel; small actions fold into one flowing sentence.",
        "Bridge scenes with natural transitions — 'उधर दूसरी तरफ', 'कुछ समय बाद', 'अब कहानी वापस आती है', "
        "'लेकिन इसी बीच', 'अगली सुबह' — used, not overused.",
        "Focus on what drives the characters: their goals, what is at stake, and their inner conflicts.",
        "Keep each character's personality consistent from scene to scene.",
        "Every paragraph moves the story forward — a listener can follow the whole story without "
        "seeing the original panels.",
        "Let tension and emotion come through in the wording instead of stating them outright.",
        "When a chapter ends, close on its strongest moment of tension.",
        "Read it back as spoken Hinglish: if a paragraph sounds like a Hindi novel, rewrite it the way "
        "an Indian YouTuber would say it.",
    ],
}

# earlier built-in defaults: projects still using them exactly get the current ones
_PREVIOUS_PROMPTS = [
    # the English rules, before the action/montage/sound-effect lines were added
    {
        "persona": DEFAULT_PROMPT["persona"],
        "rules": [
            "Write in third person, past tense.",
            "Retell dialogue in your own words. Never quote it or use quotation marks.",
            "Describe only what the panels and their text show. Do not invent events, names or motives.",
            "If the images and the text seem to disagree, trust the images for what physically happens "
            "and the text for what characters think, feel or want.",
            "Use names from the character list when you recognize a character. Otherwise describe "
            "them briefly, for example 'the tall stranger'.",
            "Write numbers as words, for example 'twenty-three' instead of '23', so the voice reads them correctly.",
            "Never mention panels, pages, images, speech bubbles or sound effects.",
            "Write a line for every scene, even a silent one with no text: say what the picture shows "
            "and what it means for the story.",
            "Write the way a storyteller speaks aloud, not a written summary: short sentences, "
            "everyday words a listener already knows, and a comma wherever a speaker would pause "
            "or breathe.",
        ],
        "styles": DEFAULT_PROMPT["styles"],
    },
    # the cinematic Hindi set, before the Hinglish explainer engine (store.HINDI_PROMPT is current)
    {
        "persona": (
            "आप एक वेबटून/मैनह्वा रीकैप वीडियो के लिए कहानी सुनाने वाले हैं — आपकी आवाज़ गर्म, स्पष्ट और "
            "पूरी तरह नाटकीय है, मानो कोई मित्र अपनी सबसे पसंदीदा कहानी सिनेमैटिक अंदाज़ में सुना रहा हो। "
            "हर मोड़ पर ओज हो: दर्शक को महसूस हो कि किस्मत कितनी बेरहम, जीत कितनी शानदार, दर्द कितना गहरा "
            "है। आपका काम दर्शक को बताना है कि इस दृश्य में कौन क्या कर रहा है, क्या चाहता है, किस दबाव में "
            "है, और कहानी में क्या नया हुआ।"
        ),
        "rules": [
            "तीसरे पुरुष में लिखें, भूतकाल का प्रयोग करें।",
            "पात्र के संवाद उनके ही शब्दों में, सीधे कहें — 'कातिल ने हँसकर कहा — सिर्फ मेहनत से कुछ नहीं होता, बेटा'; मन की बात 'उसने सोचा' से शुरू करके कहें।",
            "केवल वही बताएं जो पैनल की छवि और टेक्स्ट में दिख रहा है। घटनाएं, नाम या इरादे मन से न जोड़ें — "
            "ओज कहने के ढंग में हो, तथ्यों में नहीं।",
            "यदि छवि और टेक्स्ट अलग लगते हों तो छवि से शारीरिक क्रियाएं कहें और टेक्स्ट से पात्रों की भावनाएँ।",
            "पात्रों के नाम सूची अनुसार लिखें, अन्यथा संक्षिप्त पहचान दें (जैसे 'लंबा बदमाश')।",
            "अंकों को शब्दों में लिखें (उदाहरण: 'पच्चीस' लिखें, '25' नहीं)।",
            "पैनल, पृष्ठ या बबल का जिक्र न करें; पर जोरदार आवाज़ें शब्दों में लिखें — 'धड़ाम!', 'टिंग!', 'खट-खट'।",
            "हर दृश्य के लिए कम-से-कम एक वाक्य लिखें, उससे कुछ नया मालूम होना चाहिए।",
            "सिर्फ बोली जाने वाली भाषा लिखें — कोई **बोल्ड**, *इटैलिक* या [सीन] शीर्षक जैसी फॉर्मैटिंग नहीं; रोज़मर्रा के शब्द, और जहाँ आवाज़ ठहरती हो वहाँ विराम (,) रखें।",
        ],
        "styles": [
            "छोटे, धमाकेदार वाक्य — एक साँस में एक ही झटका: 'आसमान लाल था। महल धू-धू करके जल रहा था।'",
            "एक्शन और झटकों में असली आवाज़-शब्द गिराएं — 'धड़ाम!', 'बूम!', 'टिंग!' — और उनके बाद एक पल का सन्नाटा।",
            "शब्दों में ओज और नाटकीयता रखें: फीके वर्णन की जगह जीवंत मुहावरे — 'बदनसीब इंसान' की जगह "
            "'किस्मत इतनी बेरहम थी', 'शक्ति नहीं मिली' की जगह 'वरदान की एक बूंद तक नसीब न हुई'।",
            "किस्मत, दाँव और विरोधाभास को उकेरें — पात्र का दर्द और उसके सामने खड़ी ताकत, दोनों को बड़ा दिखाएं।",
            "हर पैनल के लिए एक-दो वाक्यों में जानकारी दें।",
            "पात्रों के लक्ष्य, दाँव और मानसिक द्वंद्व पर ध्यान दें।",
            "छोटी क्रियाएं एक बहते वाक्य में समा दें, हर कदम अलग-अलग न बताएं।",
            "वाक्य की शुरुआत बदल-बदलकर करें, नाम दोहराने की जगह सर्वनाम लगाएं।",
            "पैनलों के बीच स्वाभाविक कड़ी बनाएं, जहाँ ज़रूरत हो 'इसी बीच', 'उसके बाद', 'वहीं' जैसे शब्द उपयोग करें।",
            "हर पात्र की भाषा-मनोभाव दृश्यों में स्थिर रखें।",
            "तनाव या भावना सीधे न बताएं, वाक्यों से महसूस कराएं।",
            "हर दृश्य और अध्याय के अंत में ऐसी पंचलाइन रखें कि अगले पल की जिज्ञासा बनी रहे — 'और तभी… टिंग!'।",
        ],
    },
    # the cinematic Hindi set, before the Claude-style method
    {
        "persona": (
            "आप एक वेबटून/मैनह्वा रीकैप वीडियो के लिए कहानी सुनाने वाले हैं — आपकी आवाज़ गर्म, स्पष्ट और "
            "पूरी तरह नाटकीय है, मानो कोई मित्र अपनी सबसे पसंदीदा कहानी सिनेमैटिक अंदाज़ में सुना रहा हो। "
            "हर मोड़ पर ओज हो: दर्शक को महसूस हो कि किस्मत कितनी बेरहम, जीत कितनी शानदार, दर्द कितना गहरा "
            "है। आपका काम दर्शक को बताना है कि इस दृश्य में कौन क्या कर रहा है, क्या चाहता है, किस दबाव में "
            "है, और कहानी में क्या नया हुआ।"
        ),
        "rules": [
            "तीसरे पुरुष में लिखें, भूतकाल का प्रयोग करें।",
            "संवाद अपने शब्दों में बताएं, उद्धरण चिह्नों का प्रयोग न करें।",
            "केवल वही बताएं जो पैनल की छवि और टेक्स्ट में दिख रहा है। घटनाएं, नाम या इरादे मन से न जोड़ें — "
            "ओज कहने के ढंग में हो, तथ्यों में नहीं।",
            "यदि छवि और टेक्स्ट अलग लगते हों तो छवि से शारीरिक क्रियाएं कहें और टेक्स्ट से पात्रों की भावनाएँ।",
            "पात्रों के नाम सूची अनुसार लिखें, अन्यथा संक्षिप्त पहचान दें (जैसे 'लंबा बदमाश')।",
            "अंकों को शब्दों में लिखें (उदाहरण: 'पच्चीस' लिखें, '25' नहीं)।",
            "पैनल, पृष्ठ, बबल या साउंड इफेक्ट का कोई जिक्र न करें।",
            "हर दृश्य के लिए कम-से-कम एक वाक्य लिखें, उससे कुछ नया मालूम होना चाहिए।",
            "बोलने जैसी सरल भाषा में लिखें, रोज़मर्रा के शब्द इस्तेमाल करें, और जहाँ आवाज़ ठहरती हो वहाँ विराम (,) रखें।",
        ],
        "styles": [
            "शब्दों में ओज और नाटकीयता रखें: फीके वर्णन की जगह जीवंत मुहावरे — 'बदनसीब इंसान' की जगह "
            "'किस्मत इतनी बेरहम थी', 'शक्ति नहीं मिली' की जगह 'वरदान की एक बूंद तक नसीब न हुई'।",
            "किस्मत, दाँव और विरोधाभास को उकेरें — पात्र का दर्द और उसके सामने खड़ी ताकत, दोनों को बड़ा दिखाएं।",
            "हर पैनल के लिए एक-दो वाक्यों में जानकारी दें।",
            "पात्रों के लक्ष्य, दाँव और मानसिक द्वंद्व पर ध्यान दें।",
            "छोटी क्रियाएं एक बहते वाक्य में समा दें, हर कदम अलग-अलग न बताएं।",
            "वाक्य की शुरुआत बदल-बदलकर करें, नाम दोहराने की जगह सर्वनाम लगाएं।",
            "पैनलों के बीच स्वाभाविक कड़ी बनाएं, जहाँ ज़रूरत हो 'इसी बीच', 'उसके बाद', 'वहीं' जैसे शब्द उपयोग करें।",
            "हर पात्र की भाषा-मनोभाव दृश्यों में स्थिर रखें।",
            "तनाव या भावना सीधे न बताएं, वाक्यों से महसूस कराएं।",
            "हर दृश्य और अध्याय के अंत में ऐसी पंचलाइन रखें कि अगले पल की जिज्ञासा बनी रहे।",
        ],
    },
    # the first Hindi set, before it went cinematic (store.HINDI_PROMPT is the current one)
    {
        "persona": (
            "आप एक वेबटून/मैनह्वा रीकैप वीडियो के लिए कहानी सुनाने वाले हैं। आपकी आवाज़ गर्म और स्पष्ट है, "
            "हल्के नाटकीय अंदाज़ में, मानो कोई मित्र अपनी मनपसंद कहानी सुना रहा हो। आपका काम दर्शक को बताना "
            "है कि इस दृश्य में कौन क्या कर रहा है, क्या चाहता है, किस दबाव में है, और कहानी में क्या नया हुआ।"
        ),
        "rules": [
            "तीसरे पुरुष में लिखें, भूतकाल का प्रयोग करें।",
            "संवाद अपने शब्दों में बताएं, उद्धरण चिह्नों का प्रयोग न करें।",
            "केवल वही बताएं जो पैनल की छवि और टेक्स्ट में दिख रहा है। घटनाएं, नाम या इरादे मन से न जोड़ें।",
            "यदि छवि और टेक्स्ट अलग लगते हों तो छवि से शारीरिक क्रियाएं कहें और टेक्स्ट से पात्रों की भावनाएँ।",
            "पात्रों के नाम सूची अनुसार लिखें, अन्यथा संक्षिप्त पहचान दें (जैसे 'लंबा बदमाश')।",
            "अंकों को शब्दों में लिखें (उदाहरण: 'पच्चीस' लिखें, '25' नहीं)।",
            "पैनल, पृष्ठ, बबल या साउंड इफेक्ट का कोई जिक्र न करें।",
            "हर दृश्य के लिए कम-से-कम एक वाक्य लिखें, उससे कुछ नया मालूम होना चाहिए।",
            "बोलने जैसी सरल भाषा में लिखें, रोज़मर्रा के शब्द इस्तेमाल करें, और जहाँ आवाज़ ठहरती हो वहाँ विराम (,) रखें।",
        ],
        "styles": [
            "हर पैनल के लिए एक-दो वाक्यों में जानकारी दें।",
            "पात्रों के लक्ष्य, दाँव और मानसिक द्वंद्व पर ध्यान दें।",
            "छोटी क्रियाएं एक बहते वाक्य में समा दें, हर कदम अलग-अलग न बताएं।",
            "वाक्य की शुरुआत बदल-बदलकर करें, नाम दोहराने की जगह सर्वनाम लगाएं।",
            "पैनलों के बीच स्वाभाविक कड़ी बनाएं, जहाँ ज़रूरत हो 'इसी बीच', 'उसके बाद', 'वहीं' जैसे शब्द उपयोग करें।",
            "हर पात्र की भाषा-मनोभाव दृश्यों में स्थिर रखें।",
            "तनाव या भावना सीधे न बताएं, वाक्यों से महसूस कराएं।",
            "अध्याय के अंत में सबसे ज़्यादा तनावपूर्ण क्षण पर रुकें।",
        ],
    }, {
    "persona": (
        "You narrate recap videos of comics, manga and webtoons. Your voice is warm, clear "
        "and quietly dramatic, like a friend retelling a story they loved. You keep the "
        "audience oriented: who is acting, what they want, and what just changed."
    ),
    "rules": [
        "Write in third person, past tense.",
        "Retell dialogue in your own words. Never quote it or use quotation marks.",
        "Describe only what the panels and their text show. Do not invent events, names or motives.",
        "Use names from the character list when you recognize a character. Otherwise describe "
        "them briefly, for example 'the tall stranger'.",
        "Write numbers as words, for example 'twenty-three' instead of '23', so the voice reads them correctly.",
        "Never mention panels, pages, images, speech bubbles or sound effects.",
        "Give every panel a line, even a repeated reaction or a wordless action beat — a silent "
        "scene plays with no voice. Leave the narration empty only for panels with nothing in "
        "them, such as title cards or credits.",
    ],
    "styles": [
        "Keep each panel's narration to one or two sentences.",
        "Vary how sentences start, and use pronouns instead of repeating names.",
        "Link panels with natural transitions so the story reads as one continuous telling.",
        "Let tension and emotion come through in the wording instead of stating them outright.",
    ],
}]

# default of the single "style" box that the structured prompt replaced
_OLD_STYLE_DEFAULT = (
    "You are narrating a story recap video. Retell what happens in each panel "
    "in vivid, natural third-person past tense, as one continuous story. "
    "Do not mention panels, pages, images or speech bubbles. Keep each line "
    "to one or two sentences. Give every panel a line; use an empty string only for panels "
    "with nothing in them."
)


def prompt_for(settings: dict) -> dict:
    """The persona/rules/styles the writer gets for these settings: the Hindi set (HINDI_PROMPT) when the
    narration language is Hindi and they are still the built-in defaults — custom edits are kept."""
    lang = (settings.get("narration_language") or "").strip().lower()
    hindi = lang.startswith("hindi") or lang.startswith("hinglish")
    if hindi and all(settings.get(k) == DEFAULT_PROMPT[k] for k in DEFAULT_PROMPT):
        return {**settings, **HINDI_PROMPT}
    return settings

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _lock(pid: str) -> threading.RLock:
    # reentrant: update() holds it while calling load()
    with _locks_guard:
        return _locks.setdefault(pid, threading.RLock())


def natural_key(s: str):
    """Sort key where numbers compare by value, decimals included ("144" < "144.5" < "145")."""
    parts = re.split(r"(\d+(?:\.\d+)?)", s)
    return [float(t) if i % 2 else t.lower() for i, t in enumerate(parts)]


# ---- where projects live: the projects folder (Settings → Projects folder), one folder each, named after the
# project ("Smart Life", "Smart Life (2)"); a project is found by the id in its project.json, so a folder can be
# renamed or moved by hand while the app is closed ----

_index: dict[str, Path] = {}  # project id -> its folder
_index_lock = threading.RLock()
_projects_root: Path | None = None
PROJECT_ID = re.compile(r"[a-f0-9]{12}")


def projects_root() -> Path:
    global _projects_root
    if _projects_root is None:
        chosen = (global_settings().get("projects_dir") or "").strip()
        _projects_root = Path(chosen) if chosen else paths.DEFAULT_PROJECTS
    return _projects_root


def _read_id(folder: Path) -> str | None:
    """The project id in a folder's project.json, read from its start (the id is saved first)."""
    path = folder / "project.json"
    try:
        with open(path, "rb") as f:
            head = f.read(2048).decode("utf-8", "ignore")
        m = re.match(r'\s*\{\s*"id":\s*"([a-f0-9]{12})"', head)
        return m.group(1) if m else json.loads(path.read_text(encoding="utf-8")).get("id")
    except (OSError, ValueError, AttributeError):
        return None


def _scan():
    found = {}
    root = projects_root()
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if d.is_dir() and not d.name.endswith(".part"):
            pid = _read_id(d)
            if pid and PROJECT_ID.fullmatch(pid) and pid not in found:
                found[pid] = d
    with _index_lock:
        _index.clear()
        _index.update(found)


def project_dir(pid: str) -> Path:
    if not PROJECT_ID.fullmatch(pid):
        raise KeyError(pid)
    with _index_lock:
        d = _index.get(pid)
        if d is None or not d.is_dir():
            _scan()
            d = _index.get(pid)
    if d is None:
        raise KeyError(pid)
    return d


def folder_name(name: str) -> str:
    """A project's name as a folder name Windows accepts."""
    s = re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)).strip()[:60].rstrip(". ") or "Untitled"
    return s + "_" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", s) else s


def _free_folder(root: Path, name: str, keep: Path | None = None) -> Path:
    """root/<name>, or <name> (2), (3)... if that's taken (keep: a folder that may keep its own name)."""
    base, n = folder_name(name), 2
    d = root / base
    taken = {p.resolve() for p in _index.values()}
    while (d.exists() or d.resolve() in taken) and d != keep:
        d, n = root / f"{base} ({n})", n + 1
    return d


def new_folder(pid: str, name: str) -> Path:
    """The folder for a new project, named after it, remembered as its folder (not made yet)."""
    root = projects_root()
    root.mkdir(parents=True, exist_ok=True)
    with _index_lock:
        d = _free_folder(root, name)
        _index[pid] = d
    return d


def rename_folder(pid: str) -> Path:
    """Give a project's folder its current name. If something has a file in it open, it keeps the old one."""
    with _lock(pid), _index_lock:
        d = project_dir(pid)
        try:
            name = json.loads((d / "project.json").read_text(encoding="utf-8"))["name"]
            target = _free_folder(d.parent, name, keep=d)
            if target != d:
                d.rename(target)
                _index[pid] = d = target
        except (OSError, ValueError, KeyError) as e:
            log.info("project folder %s keeps its name: %s", d, e)
        return d


def name_folders():
    """Folders still named by project id (as before folders had names) take their project's name."""
    _scan()
    for pid, d in list(_index.items()):
        if d.name == pid:
            rename_folder(pid)


def load(pid: str) -> dict:
    path = project_dir(pid) / "project.json"
    if not path.exists():
        raise KeyError(pid)
    # read under the project's lock: on Windows a reader holding project.json open
    # makes the atomic replace in save() fail with "Access is denied"
    with _lock(pid):
        data = json.loads(path.read_text(encoding="utf-8"))
    stored = data.get("settings", {})
    old_style = stored.pop("style", None)
    if old_style and old_style != _OLD_STYLE_DEFAULT and "persona" not in stored:
        stored["persona"] = old_style  # keep a customized old prompt as the persona
    for key in DEFAULT_PROMPT:  # untouched old defaults -> current defaults; edits are kept
        if any(stored.get(key) == old[key] for old in _PREVIOUS_PROMPTS):
            stored.pop(key)
    # (video settings a project doesn't have yet: the app-wide ones from before they were per project)
    data["settings"] = {**copy.deepcopy(DEFAULT_SETTINGS), **_saved_video(), **stored, **global_settings()}
    undo = _filtered(data["settings"])  # what plugins change for this project, never saved (see save)
    if undo:
        data["_settings_undo"] = undo
    data.setdefault("characters", [])
    if "chapters" not in data:  # projects from before chapters existed
        data["chapters"] = []
        if data["pages"]:
            data["chapters"].append({"id": "c0001", "name": "Chapter 1", "source": None})
            for x in data["pages"] + data["panels"]:
                x["chapter"] = "c0001"
    scenes.place_lines(data["panels"])
    return data


def new_chapter_id(project: dict) -> str:
    n = max((int(c["id"][1:]) for c in project["chapters"]), default=0) + 1
    return f"c{n:04d}"


def page_path(project: dict, page: dict) -> Path:
    """Pages imported from a folder are read in place; uploaded ones live in the project."""
    return Path(page["src"]) if page.get("src") else project_dir(project["id"]) / "pages" / page["file"]


def sort_by_chapter(project: dict) -> None:
    """Keep pages and panels in chapter order (the list order of project['chapters'])."""
    rank = {c["id"]: i for i, c in enumerate(project["chapters"])}
    project["pages"].sort(key=lambda x: rank.get(x["chapter"], 1e9))  # stable within a chapter
    project["panels"].sort(key=lambda x: (rank.get(x["chapter"], 1e9), x["id"]))


_global_lock = threading.Lock()


def global_settings() -> dict:
    """App-wide settings. The first time, they start from the most recently used
    project's choices, so nothing set before this split is lost."""
    with _global_lock:
        try:
            saved = json.loads(GLOBAL_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if saved is None:
            saved = {}
            newest = 0.0
            old = paths.DEFAULT_PROJECTS  # (where projects were before this split)
            for f in old.glob("*/project.json") if old.exists() else []:
                try:
                    p = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if p.get("updated", 0) > newest:
                    newest = p.get("updated", 0)
                    saved = {k: v for k, v in p.get("settings", {}).items() if k in GLOBAL_KEYS}
            _write_global(saved)
        return {**{k: DEFAULT_SETTINGS[k] for k in GLOBAL_KEYS}, **{k: v for k, v in saved.items() if k in GLOBAL_KEYS}}


def _write_global(values: dict) -> None:
    GLOBAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = GLOBAL_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(values, indent=1), encoding="utf-8")
    tmp.replace(GLOBAL_FILE)


def video_defaults() -> dict:
    """The video look every new project starts with (Settings → Video): the saved global choices, else the
    defaults. A change goes onto every project's own settings too (update_global)."""
    return {**{k: DEFAULT_SETTINGS[k] for k in VIDEO_KEYS}, **_saved_video()}


def update_global(changes: dict) -> dict:
    global _projects_root
    current = global_settings()
    current.update(_saved_video())  # the saved video defaults survive this write
    current.update({k: v for k, v in changes.items() if k in GLOBAL_KEYS or k in VIDEO_KEYS})
    with _global_lock:
        _write_global(current)
    video = {k: v for k, v in changes.items() if k in VIDEO_KEYS}
    if video:  # a video look chosen app-wide goes onto every project's own settings too
        _scan()
        for pid in list(_index):
            try:
                update(pid, lambda p, video=video: p["settings"].update(video))
            except (KeyError, ValueError, OSError):
                pass
    if "projects_dir" in changes:  # (set through move_projects, which checks the folder)
        with _index_lock:
            _projects_root = None
            _index.clear()
    return current


SETTINGS_FILTERS: list = []  # plugins.Plugin.settings_filter: fn(settings) -> what it changes for a project


def _filtered(settings: dict) -> dict:
    """Apply the plugins' settings filters to a project's settings, in place. Returns what they replaced:
    {key: [whether it was there, its value before]}, so save() can put it back."""
    before = {}
    for fn in SETTINGS_FILTERS:
        try:
            changes = fn(dict(settings)) or {}
        except Exception:  # a plugin's mistake doesn't stop a project from loading
            logging.getLogger("recap.plugins").exception("A plugin's settings filter failed")
            continue
        for k, v in changes.items():
            before.setdefault(k, [k in settings, settings.get(k)])
            settings[k] = v
    return before


def save(project: dict) -> None:
    sort_by_chapter(project)
    for k, (had, value) in (project.pop("_settings_undo", None) or {}).items():  # (plugins' changes: not kept)
        if had:
            project["settings"][k] = value
        else:
            project["settings"].pop(k, None)
    # app-wide settings live in settings.json, not in each project
    project["settings"] = {k: v for k, v in project["settings"].items() if k not in GLOBAL_KEYS}
    d = project_dir(project["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(project, indent=1, ensure_ascii=False), encoding="utf-8")
    # something outside the app (antivirus, search indexer, a second copy of the app)
    # can still have the file open for a moment, so retry before giving up
    for attempt in range(20):
        try:
            tmp.replace(d / "project.json")
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05 * (attempt + 1))


def update(pid: str, fn):
    """Load, mutate with fn(project), and save under a per-project lock."""
    with _lock(pid):
        p = load(pid)
        result = fn(p)
        p["updated"] = time.time()
        save(p)
        return result if result is not None else p


def _saved_video() -> dict:
    """The video settings settings.json still holds from when they were app-wide (until 0.1.1)."""
    try:
        saved = json.loads(GLOBAL_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: saved[k] for k in VIDEO_KEYS if k in saved}


def move_video_settings():
    """Video settings were app-wide until 0.1.1: each project gets the ones it was made with (the app-wide
    choices). settings.json keeps them — they are Settings → Video's defaults again (video_defaults)."""
    old = _saved_video()
    if not old:
        return
    _scan()
    for pid in list(_index):
        try:
            f = project_dir(pid) / "project.json"
            if all(k in json.loads(f.read_text(encoding="utf-8")).get("settings", {}) for k in VIDEO_KEYS):
                continue  # has its own already — nothing to move (keeps this a once-only move)
            with _lock(pid):
                save(load(pid))  # load fills in the old app-wide ones, save keeps them (and not "updated")
        except (KeyError, ValueError, OSError) as e:
            log.warning("couldn't give project %s its video settings: %s", pid, e)


def new_project_settings() -> dict:
    """The New project dialog's starting choices: the last project's (it's often the same kind of comic and
    video), else the old app-wide ones, else the defaults."""
    out = {k: DEFAULT_SETTINGS[k] for k in NEW_PROJECT_KEYS}
    out.update(_saved_video())
    newest = max(list_all(), key=lambda x: x["updated"], default=None)
    if newest:
        s = load(newest["id"])["settings"]
        out.update({k: s[k] for k in NEW_PROJECT_KEYS if k in s and k != "youtube_safe"})
    out["default_persona"] = DEFAULT_PROMPT["persona"]  # (for the dialog's "Use the built-in one"; not saved)
    return out


def create(name: str, settings: dict | None = None) -> dict:
    """A new project; settings: the New project dialog's choices (NEW_PROJECT_KEYS), each of its default's type."""
    pid = uuid.uuid4().hex[:12]
    p = {
        "id": pid,
        "name": name.strip() or "Untitled",
        "created": time.time(),
        "updated": time.time(),
        "settings": {**copy.deepcopy(DEFAULT_SETTINGS), **video_defaults()},
        "characters": [],
        "chapters": [],
        "pages": [],
        "panels": [],
        "output": None,
    }
    for k, v in (settings or {}).items():
        if k in NEW_PROJECT_KEYS:
            kind = type(DEFAULT_SETTINGS[k])
            p["settings"][k] = (v in (True, "true", 1, "1")) if kind is bool else kind(v)
    d = new_folder(pid, p["name"])
    for sub in ("pages", "panels", "audio", "output"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    save(p)
    return load(pid)


def list_all() -> list[dict]:
    _scan()  # (folders added or removed by hand show up too)
    out = []
    for pid in list(_index):
        try:
            p = load(pid)
        except (KeyError, ValueError):
            continue
        out.append({
            "id": p["id"], "name": p["name"], "updated": p.get("updated", 0), "folder": str(project_dir(pid)),
            "chapters": len(p["chapters"]), "pages": len(p["pages"]), "panels": len(p["panels"]),
            **_progress(p),
        })
    return sorted(out, key=lambda x: -x["updated"])


def _progress(p: dict) -> dict:
    """How far a project is, for the library's cards: its kind of comic, the chapters with panels, with every scene
    narrated and with every line voiced, whether its video is made, and how many characters it names."""
    s = p.get("settings", {})
    kind = ("webtoon" if s.get("layout") == "webtoon" else "manga" if s.get("layout") == "pages"
            and s.get("reading_direction") == "rtl" else "comic" if s.get("layout") == "pages" else "")
    by_chapter: dict = {}
    for x in p["panels"]:
        c = by_chapter.setdefault(x.get("chapter"), {"panels": 0, "scenes": 0, "written": 0, "lines": 0, "voiced": 0})
        c["panels"] += 1
        if x.get("joined"):
            continue
        c["scenes"] += 1
        if (x.get("narration") or "").strip():
            c["written"] += 1
            c["lines"] += 1
            if x.get("audio"):
                c["voiced"] += 1
    found = written = voiced = 0
    for ch in p["chapters"]:
        c = by_chapter.get(ch["id"])
        if not c or not c["panels"]:
            continue
        found += 1
        if c["scenes"] and c["written"] == c["scenes"]:
            written += 1
            if c["voiced"] == c["lines"]:
                voiced += 1
    out = p.get("output") or {}
    seconds = sum(x.get("seconds") or 0 for x in out.get("parts") or []) if out else 0
    yt = p.get("youtube") or {}
    first = (p["pages"][0] if p["pages"] and isinstance(p["pages"][0], dict) else {}).get("file")
    cover = yt.get("file") or (f"pages/{first}" if first else None)  # (the thumbnail, else page one)
    # where its video has been posted: the services' names, written by the posting plugins (p["posted"]: name → when)
    posted = sorted(k for k in (p.get("posted") or {}) if isinstance(k, str))
    return {"kind": kind, "found": found, "written": written, "voiced": voiced, "video": bool(out), "seconds": seconds,
            "characters": len([c for c in p.get("characters", []) if c.get("name")]),
            "youtube": bool(yt), "cover": cover, "posted": posted}


def delete(pid: str) -> None:
    d = project_dir(pid)
    shutil.rmtree(d, ignore_errors=True)
    with _index_lock:
        _index.pop(pid, None)


# ---- the projects folder moving (Settings → Projects folder) ----

MOVE = {"state": "idle", "done": 0, "total": 0, "message": "", "error": None}


def check_folder(folder: str) -> Path:
    """A folder the projects can go in: a full path, writable, and not inside the app or a project."""
    path = Path(folder.strip().strip('"')).expanduser()
    if not path.is_absolute():
        raise ValueError("Give the full path of a folder, such as D:\\Recaps.")
    path = path.resolve()
    if path.is_relative_to(ROOT.resolve()) and paths.INSTALLED:
        raise ValueError("That's inside Recap Studio's own folder, which updates replace. Pick another folder.")
    for d in _index.values():
        if path.is_relative_to(d.resolve()):
            raise ValueError(f"That's inside the project folder {d}. Pick another folder.")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".recap-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise ValueError(f"Recap Studio can't save in {path}: {e.strerror or e}")
    return path


def move_projects(folder: str, move: bool) -> dict:
    """Use another projects folder. move: take every project there, each in its own folder (on the same drive
    each is renamed across; to another drive all are copied first, and the old copies go only once every one
    has arrived, so a failure leaves them all where they were). Otherwise the old folder keeps its projects,
    and they show again if it's chosen again."""
    new = check_folder(folder)
    old = projects_root()
    if new == old.resolve():
        return MOVE
    _scan()
    if not move or not _index:
        update_global({"projects_dir": str(new)})
        MOVE.update(state="idle", done=0, total=0, message=f"Projects folder: {new}", error=None)
        return MOVE
    if MOVE["state"] == "moving":
        raise ValueError("The projects are already being moved.")
    MOVE.update(state="moving", done=0, total=len(_index), message="Moving the projects", error=None)
    threading.Thread(target=_move_all, args=(old, new), daemon=True, name="move-projects").start()
    return MOVE


def _same_drive(a: Path, b: Path) -> bool:
    return os.stat(a).st_dev == os.stat(b).st_dev


def _move_all(old: Path, new: Path):
    folders = dict(_index)
    done: list[tuple[Path, Path]] = []
    same_drive, copying = True, None
    try:
        same_drive = _same_drive(old, new)
        for pid, d in folders.items():
            with _lock(pid):
                target = new / d.name
                n = 2
                while target.exists():
                    target, n = new / f"{d.name} ({n})", n + 1
                MOVE["message"] = f"Moving {d.name}"
                if same_drive:
                    d.rename(target)
                else:
                    copying = target  # (half a copy is removed if it fails)
                    shutil.copytree(d, target)
                    copying = None
                done.append((d, target))
                MOVE["done"] = len(done)
        if not same_drive:
            for d, _ in done:
                shutil.rmtree(d, ignore_errors=True)
        update_global({"projects_dir": str(new)})
        MOVE.update(state="idle", message=f"Moved {len(done)} projects to {new}")
    except Exception as e:  # put back what moved (or remove the copies): everything stays where it was
        log.exception("moving the projects")
        if isinstance(e, shutil.Error) and e.args and e.args[0]:  # copytree's list of (from, to, why)
            e = OSError(f"{e.args[0][0][2]} (and {len(e.args[0]) - 1} more)" if len(e.args[0]) > 1 else e.args[0][0][2])
        if copying is not None:
            shutil.rmtree(copying, ignore_errors=True)
        for d, target in reversed(done):
            try:
                if same_drive:
                    target.rename(d)
                else:
                    shutil.rmtree(target, ignore_errors=True)
            except OSError:
                pass
        with _index_lock:
            _index.clear()
        MOVE.update(state="error", error=f"{e}. Nothing was moved; the projects are still in {old}.")


# ---- an installed copy from before the standard places (0.1.0 kept everything next to itself) ----

def move_old_layout():
    """Move an installed copy's data folder from beside the app to Windows' places (paths.py):
    settings and keys to %APPDATA%, add-ons to %LOCALAPPDATA%, projects to the projects folder."""
    old = ROOT / "data"
    if not paths.INSTALLED or not old.is_dir():
        return
    log.info("moving %s to the standard places", old)
    DATA_ROOT.mkdir(parents=True, exist_ok=True)

    def move(src: Path, dest: Path):
        try:
            if src.exists() and not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dest))
        except OSError as e:
            log.warning("couldn't move %s to %s: %s", src, dest, e)
    if old.is_dir():
        for f in old.iterdir():
            if f.name in ("projects", "addons", "updates", "app.json"):
                continue
            move(f, DATA_ROOT / f.name)
        move(old / "addons", ADDONS_DIR)
        root = projects_root()
        root.mkdir(parents=True, exist_ok=True)
        for d in sorted((old / "projects").iterdir()) if (old / "projects").is_dir() else []:
            if d.is_dir() and (d / "project.json").exists():
                pid = _read_id(d) or d.name
                try:
                    name = json.loads((d / "project.json").read_text(encoding="utf-8")).get("name") or d.name
                except (OSError, ValueError):
                    name = d.name
                with _index_lock:
                    target = _free_folder(root, name)
                move(d, target)
                if target.exists():
                    with _index_lock:
                        _index[pid] = target
        shutil.rmtree(old / "updates", ignore_errors=True)
        (old / "app.json").unlink(missing_ok=True)
        for d in (old / "projects", old):
            try:
                d.rmdir()  # only if empty: anything that couldn't move stays
            except OSError:
                pass
