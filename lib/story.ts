/**
 * AI story generation — writes the spoken narration for a scene.
 *
 * Goes through generateAIText (lib/ai.ts), so only the two configured
 * providers are ever used: the active one picked at /settings (gemini or
 * ollama) first, the other as fallback. No other AI service is involved.
 */

import { generateAIText, getAiProvider } from '@/lib/ai';
import { generateWithGeminiPdf } from '@/lib/gemini';
import { generateWithOllama } from '@/lib/ollama';
import { translateText } from '@/lib/translate';

/** True when the text actually contains Devanagari — small models sometimes
 *  ignore the "write in Hinglish" instruction and answer in pure English.
 *  Hinglish narration is Devanagari-script but freely mixes English loanwords
 *  spelled in Devanagari — the Latin ratio stays low; pure English fails. */
const looksHindi = (t: string) => {
  const dev = (t.match(/[ऀ-ॿ]/g) || []).length;
  const latin = (t.match(/[A-Za-z]/g) || []).length;
  return dev > 0 && latin <= dev * 0.25;
};

/**
 * English sentences written in Devanagari ("व्हाट डू आई नीड टू डू") are common
 * function words of English spelled out phonetically - count them.
 */
const TRANSLIT_ENGLISH = new RegExp(
  '(?:^|[\\s“"‘\'(])(?:व्हाट|व्हेयर|व्हेन|व्हाई|हाउ|डू|डोंट|डिड|इज़|वाज़|वॉज|आई|यू|माय|योर|हिज़|दिस|दैट|ऑफ|ऑन|एंड|बट|बिकॉज़|बिकॉज|जस्ट|कांट|कैन|विल|शुड|वुड|कुड|हैव|हैज़|टू|ए|द|इफ|यस|प्लीज़|थैंक्स|सॉरी|आई\'म|वांट|नीड|बिकम)(?=[\\s”"’\'.,!?।]|$)',
  'g'
);
const translitCount = (t: string) => (t.match(TRANSLIT_ENGLISH) || []).length;

/** Rewrite transliterated-English sentences into proper Hinglish (one retry). */
async function fixTransliteration(text: string): Promise<string> {
  if (translitCount(text) < 4) return text;
  try {
    const fixed = (
      await generateAIText(
        `The Hinglish narration below contains full English sentences transliterated into Devanagari (e.g. "व्हाट डू आई नीड टू डू"). Rewrite those sentences as natural Hinglish — keep single English loanwords in Devanagari (पावर, लेवल, बॉस, स्किल, डंजन, etc.) but turn full English grammar into spoken Hindi meaning ("जादूगर बनने के लिए मुझे क्या करना होगा?"). Keep the casual YouTube narrator tone, the story order and length, and keep the SHORT spoken sentences and "..." pause marks — do not merge sentences into long written-style clauses. Output ONLY the corrected text.\n\nText:\n${text}`
      )
    ).trim();
    return fixed && translitCount(fixed) < translitCount(text) ? fixed : text;
  } catch {
    return text;
  }
}

/** Guarantee Hindi output — translate when the story came back in English, and remove transliterated English. */
async function ensureHindi(text: string): Promise<string> {
  if (looksHindi(text)) return fixTransliteration(text);
  try {
    const hi = (await translateText(text, 'hi')).trim();
    return hi || text;
  } catch {
    return text;
  }
}

export { splitStoryForSegments } from '@/lib/storySplit';

export interface SceneStoryContext {
  seriesTitle?: string;
  chapterTitle?: string;
  chapterNumber?: number;
  sceneTitle?: string;
  /** Raw OCR text extracted from the page this scene shows. */
  ocrText?: string;
  /** Existing narration — when present the task is a rewrite/improve. */
  existingNarration?: string;
  /** Previous scenes' narration, in order — keeps the voice consistent. */
  previousNarrations?: string[];
  /** Extra user instruction, e.g. "make it more dramatic". */
  instruction?: string;
}

/** Strip wrapping quotes / labels small models like to add. */
function cleanNarration(text: string): string {
  let out = text.trim();
  out = out.replace(/^(narration|narrator|voiceover|scene|script)\s*[:\-–]\s*/i, '');
  out = out.trim();
  if (out.length > 2 && out.startsWith('"') && out.endsWith('"')) out = out.slice(1, -1).trim();
  return out;
}

export async function generateSceneStory(ctx: SceneStoryContext): Promise<string> {
  const source = (ctx.ocrText || '').trim();
  const existing = (ctx.existingNarration || '').trim();
  if (!source && !existing) {
    throw new Error('Nothing to base the story on — upload a PDF with embedded text first');
  }

  const lines: string[] = [
    'You are a popular Hindi YouTube manhwa narrator — you explain manhwa stories in engaging Hinglish while panels are shown. Your words are read aloud by a voice engine, so write SPOKEN language, not essay language.',
  ];

  if (ctx.seriesTitle) {
    lines.push(`Series: "${ctx.seriesTitle}" — Chapter ${ctx.chapterNumber ?? ''} "${ctx.chapterTitle || ''}"`.trim());
  }

  const prev = (ctx.previousNarrations || []).filter(Boolean);
  if (prev.length) {
    lines.push('', 'Narration of the previous scene(s), for continuity:');
    prev.forEach((p) => lines.push(`- ${p}`));
  }

  if (source) {
    lines.push('', 'Text extracted from this comic page (dialogue and captions):', '"""', source, '"""');
  }
  if (existing && !source) {
    lines.push('', 'Current narration draft to rewrite:', '"""', existing, '"""');
  }

  lines.push(
    '',
    source
      ? 'Task: narrate this scene as the next beat of the story. One voiceover (~50-90 words) made of many SHORT spoken sentences — 5-12 words each, fragments welcome, "..." for pauses. Do not mention panels, pages, OCR, or formatting.'
      : 'Task: rewrite the draft into a tighter spoken explanation (~40-70 words): short punchy sentences, mood, action, stakes, quoted dialogue.',
  );
  if (ctx.instruction?.trim()) lines.push(`Extra instruction: ${ctx.instruction.trim()}`);
  lines.push(
    'Write in HINGLISH (Devanagari script — casual Hindi mixed with English words).',
    NARRATION_STYLE,
    'Output ONLY the narration text — no labels, no markdown, no preamble.'
  );

  const text = cleanNarration(await generateAIText(lines.join('\n')));
  if (!text) throw new Error('AI provider returned an empty story');
  return ensureHindi(text);
}

/* ------------------------------------------------------------------ */
/* Whole-chapter stories — one AI call produces a cinematic story for   */
/* every page at once. Gemini gets the actual PDF (it reads the pages   */
/* visually, so scanned chapters work); Ollama gets the embedded text   */
/* of every page concatenated. Active provider first, other as fallback. */
/* ------------------------------------------------------------------ */

export interface ChapterStoryInput {
  /** Pages in reading order — `order` is the 1-based PDF page number. */
  pages: { order: number; extractedText?: string }[];
  /** Source PDF bytes (stored on the chapter) — required for the Gemini path. */
  pdfBuffer?: Buffer | null;
  seriesTitle?: string;
  chapterTitle?: string;
  chapterNumber?: number;
  /** Recaps + characters of earlier chapters (lib/memory.ts). */
  memory?: string;
  /**
   * Called when the Ollama text path is reached but no page has text (image-only
   * chapter): should read the pages (vision) and return them with text filled in.
   */
  ensureText?: () => Promise<{ order: number; extractedText?: string }[]>;
}

export interface ChapterStory {
  /** 1-based page number the story belongs to. */
  page: number;
  story: string;
}

/**
 * Hinglish manhwa recap narration — modelled on how real Hindi YouTube
 * narrators (FictionTube, Manhwa God, Cinema Sanskriti, Ryuk 2.0) actually
 * talk: casual Devanagari-script Hinglish, present-tense, hype, viewer hooks.
 * Written to be SPOKEN by TTS — short breaths, pause punctuation, spoken
 * grammar — so the audio sounds like a person talking, not an essay.
 */
const NARRATION_STYLE = `NARRATION STYLE — You are a popular Hindi YouTube manhwa narrator. Your audience is Indian teens/young adults who watch manhwa recap videos. Write like you are TALKING to them — casual, hype, engaging Hinglish in Devanagari script. The text will be read aloud by a voice engine, so it MUST be written like speech, not like an essay.

LANGUAGE — HINGLISH (Devanagari script):
- Base language is casual spoken Hindi but FREELY mix English words that Indian youth naturally use — पावर, लेवल, बॉस, डंजन, हंटर, रैंक, स्किल, एबिलिटी, सिस्टम, क्वेस्ट, फाइट, अटैक, डिफेंस, मॉन्स्टर, गिल्ड, पार्टी, इनसेन, नेक्स्ट लेवल, literally, ट्विस्ट, शॉक, रिवील, बैकस्टोरी, फ्लैशबैक, ओवरपावर्ड, अंडरएस्टिमेट, etc. Names always in Devanagari as pronounced.
- NEVER write full English sentences in Devanagari (wrong: "व्हाट डू आई नीड टू डू"). English words go INSIDE Hindi sentences naturally: "उसकी पावर literally नेक्स्ट लेवल होती है" ✓, "उसने एक इनसेन अटैक मारा" ✓.
- NEVER use formal/literary Hindi (wrong: "तत्पश्चात", "अतएव", "किन्तु", "जिससे", "जहां", "उसके पश्चात"). Use spoken forms: "लेकिन", "तो", "बस", "अब", "वो", "और फिर".
- Write numbers as words: "तीन" not "3", "सौ" not "100".

SPOKEN RHYTHM — this is what makes it sound human, not AI:
- SHORT sentences. 5-12 words each. Fragments are GOOD — real narrators chop: "दो बच्चे। खेल रहे हैं। जादूगर और मॉन्स्टर का खेल।"
- One idea per sentence. NEVER chain clauses with "जहां", "जिससे", "जो", "क्योंकि" into a long sentence — break them into separate short sentences instead.
- Use "..." for dramatic beats — the voice pauses there: "और तभी... बूम!", "लेकिन उसे नहीं पता था... कि आगे क्या आने वाला है।"
- Use "!" and "?" naturally — questions to the viewer: "और अब? अब क्या होगा?", exclamations: "भाई ये तो इनसेन है!"
- Vary the rhythm — a tiny punch sentence after a flowing one: "वो भागता है। भागता रहता है। और फिर... रुक जाता है।"
- Repeat words for emphasis like people actually do: "बहुत, बहुत खतरनाक", "दूर-दूर तक".
- Natural fillers occasionally: "देखो", "मतलब", "यार", "सीरियसली", "सच में" — the way a friend retells a story, not a newsreader.
- NO dashes, NO brackets, NO colons, NO bullet-style phrasing — only "।" "," "..." "?" "!" as punctuation.

TONE — YouTube manhwa narrator energy:
- Present tense narration — "तो यहां पे हमें दिखता है", "वो बंदा literally सबको शॉक कर देता है", "उसकी हालत बहुत खराब है"
- Conversational connectors: "तो भाई", "अब यहां पे", "और सबसे बड़ी बात", "लेकिन wait करो", "तभी अचानक", "देखो", "और ऊपर से", "बस यहीं पर twist आता है"
- Hype and emotion: "भाई ये literally इनसेन है", "और यहां पे एक बहुत बड़ा रिवील होता है", "imagine करो", "बिल्कुल"
- Address the viewer: "तो दोस्तों", "अब सोचो", "देखते हैं आगे क्या होता है"

EXAMPLE — wrong vs right:
✗ WRITTEN (sounds robotic): "कहानी की शुरुआत होती है एक छोटे से गांव से, जहां दो मासूम बच्चे जादूगर और मॉन्स्टर का खेल खेल रहे हैं, जिसमें लड़का लकड़ी की छड़ी को जादुई वैंड समझकर लड़की पर वार कर देता है।"
✓ SPOKEN (sounds human): "तो भाई कहानी शुरू होती है... एक छोटे से गांव में। दो बच्चे खेल रहे हैं। जादूगर और मॉन्स्टर का खेल। लड़के के हाथ में लकड़ी की छड़ी है... और बस! वो सीधा लड़की पे मार देता है।"

STORY STRUCTURE:
- Tell the story: who the character is, what happens, why it matters, their emotions and beliefs. Do NOT describe panels, art, colours or camera.
- Dialogue becomes narrated speech: "वो बोलता है कि मुझे और strong बनना होगा" or at most one short quoted line.
- ONLY the very first part of a chapter may open with a hook ("तो भाई इस chapter में literally सब कुछ बदल जाता है"). Every later part just continues — no greetings, no re-intro.
- Build curiosity with reveals and emphasis. End the chapter on a cliffhanger: "लेकिन जो अब होने वाला है... वो किसी ने सोचा भी नहीं था।"
- CHARACTER NAMES: use a character's name ONLY if that exact name appears in the provided text/images (or in the STORY MEMORY character list from earlier chapters), and only from the page where it first appears. Before that, call the person by what they are — "वो बंदा", "बुज़ुर्ग आदमी", "वो लड़की", "एक अजनबी". Once the text names them, use that name from then on.
- Every part continues the previous one smoothly — one story told in a single breath. Use ONLY the characters, names and events that are in the provided text/images — never invent plot.`;

const STORY_BODY =
  `For EVERY page of this comic chapter, write that page's part of the story as a spoken voiceover (~50-90 words made of many SHORT sentences — 5-12 words each, fragments welcome, "..." for pauses) — together all pages must read as ONE continuous story told by a Hindi YouTube manhwa narrator. This text goes straight into a TTS voice engine, so it must sound like a person TALKING, never an essay. Never mention panels, pages, images or formatting inside the story text. Write in HINGLISH (Devanagari script — casual Hindi mixed with English words Indian youth use).

${NARRATION_STYLE}`;

const STORY_TASK = (n: number, pageRange?: string) =>
  `${STORY_BODY}\n\nReturn STRICT JSON — an array of exactly ${n} objects, one per page${pageRange ? ` — use page numbers ${pageRange} exactly as given` : ' in page order, page numbers 1-based'}:
[{"page": 1, "story": "..."}]
No markdown fences, no commentary, nothing outside the JSON array.`;

/**
 * Gemini's task — same stories, but the ONE response also carries the chapter
 * recap + character list for the series memory, so a whole chapter costs a
 * single API request (daily quotas are tight).
 */
const STORY_TASK_FULL = (n: number) =>
  `${STORY_BODY}\n\nReturn STRICT JSON — one object with this shape:
{"stories": [{"page": 1, "story": "..."}, ... exactly ${n} entries, one per page in page order, page numbers 1-based],
 "recap": "<4-6 sentence Hinglish recap of the whole chapter - the main events and how it ends, same narrator tone>",
 "characters": [{"name": "<name in Devanagari>", "nameInSource": "<the same name exactly as it is written in the comic>", "description": "<who they are + how they look, one short Hinglish sentence>", "role": "<role e.g. hero, villain, ally>"}]}
List ONLY characters whose name is explicitly written or spoken in this chapter - never guess or invent a name; unnamed characters stay out.
No markdown fences, no commentary, nothing outside the JSON object.`;

const tryJson = (s: string): any => {
  try {
    return JSON.parse(s);
  } catch {
    return undefined;
  }
};

const toStory = (e: any): ChapterStory => ({
  page: Number(e?.page ?? e?.pageNumber ?? e?.order),
  story: String(e?.story ?? e?.narration ?? '').trim(),
});
const validStory = (s: ChapterStory) => Number.isInteger(s.page) && s.page >= 1 && !!s.story;

/** Pull the JSON array out of a possibly chatty model response. */
export function parseChapterStories(text: string): ChapterStory[] {
  let arr: any;
  const start = text.indexOf('[');
  const end = text.lastIndexOf(']');
  if (start >= 0 && end > start) arr = tryJson(text.slice(start, end + 1));

  if (!Array.isArray(arr)) {
    // Small models often skip the array — a lone {"page":..,"story":..}
    // object or a wrapper like {"stories":[...]}. Recover both.
    const obj = tryJson(text.trim());
    if (Array.isArray(obj)) arr = obj;
    else if (obj && typeof obj === 'object') {
      const inner = Object.values(obj).find((v) => Array.isArray(v));
      arr = inner ?? [obj];
    }
  }
  if (!Array.isArray(arr)) return [];
  return arr.map(toStory).filter(validStory);
}

export interface ChapterGenPayload {
  stories: ChapterStory[];
  recap?: string;
  characters?: any[];
}

/**
 * Gemini's whole-chapter response: one object {stories, recap, characters}.
 * Tolerates a bare array / differently-shaped wrappers the model might emit.
 */
export function parseChapterPayload(text: string): ChapterGenPayload {
  const a = text.indexOf('{');
  const b = text.lastIndexOf('}');
  const obj = a >= 0 && b > a ? tryJson(text.slice(a, b + 1)) : undefined;
  if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
    const rawStories = Array.isArray(obj.stories) ? obj.stories : Array.isArray(obj.pages) ? obj.pages : undefined;
    if (rawStories) {
      return {
        stories: rawStories.map(toStory).filter(validStory),
        recap: String(obj.recap || '').trim() || undefined,
        characters: Array.isArray(obj.characters) ? obj.characters : undefined,
      };
    }
  }
  return { stories: parseChapterStories(text) };
}

/**
 * Fix non-Hindi / transliterated stories in ONE extra request at most —
 * a whole chapter must stay cheap on daily quotas, so never one call per
 * story. Keeps the originals when the fix can't be produced or isn't better.
 */
async function fixStoriesHindi(stories: ChapterStory[]): Promise<void> {
  const bad = stories.filter((s) => !looksHindi(s.story) || translitCount(s.story) >= 3);
  if (!bad.length) return;
  try {
    const fixed = parseChapterStories(
      await generateAIText(
        `Rewrite EACH narration below as engaging Hinglish (Devanagari script) — casual spoken Hindi mixed with English words Indian youth use (पावर, लेवल, बॉस, स्किल, इनसेन, etc.). Turn full English sentences into natural Hinglish meaning. Keep the YouTube manhwa narrator energy, story content, order and length, and keep SHORT spoken sentences with "..." pause marks (this text is read aloud by a voice engine — no long written-style clauses). Return STRICT JSON only — [{"page": N, "story": "..."}] with the same page numbers.\n\n` +
          bad.map((s) => `{"page": ${s.page}, "story": ${JSON.stringify(s.story)}}`).join('\n')
      )
    );
    for (const f of fixed) {
      const orig = stories.find((s) => s.page === f.page);
      if (orig && (looksHindi(f.story) || translitCount(f.story) < translitCount(orig.story))) orig.story = f.story;
    }
  } catch {
    /* keep the originals */
  }
}

/**
 * Generate a cinematic story for every page of the chapter in one shot.
 * The active provider (/settings) is tried first; the other is the fallback.
 * Gemini consumes the stored PDF directly (visual); Ollama needs the pages'
 * embedded text. Throws when no provider can produce stories.
 */
export async function generateChapterStories(
  input: ChapterStoryInput
): Promise<{
  stories: ChapterStory[];
  provider: 'gemini' | 'ollama';
  fallbackReason?: string;
  /** Recap + characters returned inside Gemini's single response (no extra call). */
  memory?: { recap?: string; characters?: any[] };
}> {
  const n = input.pages.length;
  const context =
    (input.seriesTitle
      ? `Series: "${input.seriesTitle}" — Chapter ${input.chapterNumber ?? ''} "${input.chapterTitle || ''}".\n\n`
      : '') + (input.memory?.trim() ? `${input.memory.trim()}\n\n` : '');
  const prompt = context + STORY_TASK_FULL(n);

  let hasText = input.pages.some((p) => (p.extractedText || '').trim());
  const chunkPrompt = (chunk: { order: number; extractedText?: string }[]) =>
    context +
    `A comic chapter's page text follows, one block per page.\n\n` +
    chunk
      .map((p) => `=== PAGE ${p.order} ===\n${(p.extractedText || '').trim() || '(no text)'}`)
      .join('\n\n') +
    `\n\n${chunk[0].order > 1 ? 'These pages CONTINUE the chapter - do not open with a hook or introduction. ' : ''}${STORY_TASK(chunk.length, `${chunk[0].order} to ${chunk[chunk.length - 1].order}`)}`;

  /**
   * Ollama: ONE request over the whole chapter first — same {stories, recap,
   * characters} shape as Gemini. Small local models can lose track or truncate
   * the JSON on long chapters, so any page the single call missed is filled by
   * the chunked pass (8 pages per request, forced-JSON, real page numbers).
   */
  const OLLAMA_CHUNK = 8;
  const ollamaGenerate = async (): Promise<{ stories: ChapterStory[]; memory?: { recap?: string; characters?: any[] } }> => {
    const out: ChapterStory[] = [];
    let memory: { recap?: string; characters?: any[] } | undefined;
    try {
      const payload = parseChapterPayload(
        await generateWithOllama(
          context +
            `A comic chapter's page text follows, one block per page.\n\n` +
            input.pages.map((p) => `=== PAGE ${p.order} ===\n${(p.extractedText || '').trim() || '(no text)'}`).join('\n\n') +
            `\n\n${STORY_TASK_FULL(n)}`,
          { format: 'json' }
        )
      );
      out.push(...payload.stories);
      if (payload.recap || payload.characters) memory = { recap: payload.recap, characters: payload.characters };
      if (out.length >= n) return { stories: out, memory };
    } catch (e: any) {
      console.warn('[story] ollama whole-chapter pass failed, falling back to chunks:', e?.message || e);
    }
    // Fill only the pages the single call missed.
    for (let i = 0; i < n; i += OLLAMA_CHUNK) {
      const chunk = input.pages.slice(i, i + OLLAMA_CHUNK).filter((p) => !out.some((s) => s.page === p.order));
      if (!chunk.length) continue;
      const stories = parseChapterStories(await generateWithOllama(chunkPrompt(chunk), { format: 'json' }));
      out.push(...stories.filter((s) => !out.some((o) => o.page === s.page)));
      // Small local models often skip pages - retry each missing page alone
      for (const p of chunk) {
        if (out.some((s) => s.page === p.order) || !(p.extractedText || '').trim()) continue;
        try {
          const one = parseChapterStories(await generateWithOllama(chunkPrompt([p]), { format: 'json' }));
          const hit = one.find((s) => s.page === p.order) ?? (one.length === 1 ? { ...one[0], page: p.order } : undefined);
          if (hit) out.push(hit);
        } catch (e: any) {
          console.warn(`[story] ollama retry for page ${p.order} failed:`, e?.message || e);
        }
      }
    }
    return { stories: out, memory };
  };

  const provider = await getAiProvider();
  const order = provider === 'ollama' ? (['ollama', 'gemini'] as const) : (['gemini', 'ollama'] as const);

  let lastErr: any = new Error('No AI provider could generate stories');
  let firstReason = '';
  for (const p of order) {
    try {
      if (p === 'gemini') {
        if (!input.pdfBuffer?.length) {
          lastErr = new Error('No PDF stored for this chapter — Gemini needs the document');
          continue;
        }
        const payload = parseChapterPayload(await generateWithGeminiPdf(prompt, input.pdfBuffer));
        if (payload.stories.length) {
          await fixStoriesHindi(payload.stories);
          return {
            stories: payload.stories,
            provider: 'gemini',
            fallbackReason: firstReason || undefined,
            memory:
              payload.recap || payload.characters
                ? { recap: payload.recap, characters: payload.characters }
                : undefined,
          };
        }
        lastErr = new Error('Gemini returned no parseable stories');
      } else {
        if (!hasText && input.ensureText) {
          input.pages = await input.ensureText();
          hasText = input.pages.some((p) => (p.extractedText || '').trim());
        }
        if (!hasText) {
          lastErr = new Error('Ollama needs page text — this chapter has no readable text (try Gemini, it can read the pages visually)');
          continue;
        }
        const { stories, memory } = await ollamaGenerate();
        if (stories.length) {
          await fixStoriesHindi(stories);
          return { stories, provider: 'ollama', fallbackReason: firstReason || undefined, memory };
        }
        lastErr = new Error('Ollama returned no parseable stories');
      }
    } catch (e: any) {
      lastErr = e;
      console.warn(`[story] ${p} chapter generation failed:`, e?.message || e);
    }
    if (!firstReason) firstReason = lastErr?.message || String(lastErr);
  }
  throw lastErr;
}

/**
 * Narration for ONE detected scene, grounded in what that scene actually
 * contains (its own dialogue + action). The page/chapter story is context for
 * the plot only - events that belong to other scenes must not be narrated.
 */
export async function generateAlignedSceneNarration(ctx: {
  seriesTitle?: string;
  chapterTitle?: string;
  chapterNumber?: number;
  pageStory?: string;
  sceneIndexOnPage: number;
  scenesOnPage: number;
  text: string;
  action: string;
  nextText?: string;
  previousNarrations?: string[];
  /** Earlier chapters' memory block. */
  memory?: string;
  /** Names of known characters the vision model saw in THIS scene. */
  characters?: string[];
  /** Description of unknown/new characters seen. */
  newCharacters?: string;
}): Promise<string> {
  const lines = [
    'You are a popular Hindi YouTube manhwa narrator. Narrate ONE scene — match exactly what is shown and said in THIS scene. Engaging Hinglish in Devanagari script. Your words are read aloud by a voice engine, so write SPOKEN language — short sentences, pause beats — not essay language.',
  ];
  if (ctx.seriesTitle) {
    lines.push(`Series: "${ctx.seriesTitle}" - Chapter ${ctx.chapterNumber ?? ''} "${ctx.chapterTitle || ''}"`.trim());
  }
  if (ctx.memory) lines.push('', ctx.memory);
  if (ctx.pageStory?.trim()) {
    lines.push('', 'Story of the whole page, for plot context ONLY (do NOT retell parts that belong to other scenes):', '"""', ctx.pageStory.trim(), '"""');
  }
  const prev = (ctx.previousNarrations || []).filter(Boolean);
  if (prev.length) {
    lines.push('', 'Narration of the previous scenes (already told - continue from here, do not repeat):');
    prev.forEach((p) => lines.push(`- ${p}`));
  }
  lines.push('', `This is scene ${ctx.sceneIndexOnPage} of ${ctx.scenesOnPage} on its page.`);
  lines.push(`What THIS scene shows: ${ctx.action || '(unclear)'}`);
  if (ctx.characters?.length) lines.push(`Known characters visible in THIS scene (use these exact names): ${ctx.characters.join(', ')}`);
  if (ctx.newCharacters?.trim()) lines.push(`Other characters visible (NOT named yet - describe them, never invent a name): ${ctx.newCharacters.trim()}`);
  lines.push(ctx.text.trim() ? `Dialogue/text in THIS scene:\n${ctx.text.trim()}` : 'This scene has no dialogue - narrate the action and emotion only.');
  if (ctx.nextText?.trim()) lines.push('', `Dialogue of the NEXT scene (do NOT narrate it here):\n${ctx.nextText.trim()}`);
  lines.push(
    '',
    'Task: narrate only this scene - what the characters say (as narration) and do in it. ~40-80 words as SHORT spoken sentences (5-12 words each, "..." for pauses). Do not mention panels, images or formatting.',
    'Write in HINGLISH (Devanagari script — casual Hindi mixed with English words).',
    NARRATION_STYLE,
    'Output ONLY the narration text - no labels, no markdown, no preamble.'
  );
  const text = cleanNarration(await generateAIText(lines.join('\n')));
  if (!text) throw new Error('AI provider returned an empty narration');
  return ensureHindi(text);
}
