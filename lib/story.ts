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
 *  ignore the "write in Hindi" instruction and answer in English. */
const looksHindi = (t: string) => {
  const dev = (t.match(/[ऀ-ॿ]/g) || []).length;
  const latin = (t.match(/[A-Za-z]/g) || []).length;
  return dev > 0 && latin <= dev * 0.15;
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

/** Rewrite English-in-Devanagari into real Hindi (one retry; keeps the better text). */
async function fixTransliteration(text: string): Promise<string> {
  if (translitCount(text) < 3) return text;
  try {
    const fixed = (
      await generateAIText(
        `The Hindi narration below contains English sentences written in Devanagari letters (for example "व्हाट डू आई नीड टू डू टू बिकम ए विज़ार्ड?"). Rewrite the WHOLE text in natural spoken Hindi: translate every such English sentence into proper Hindi meaning (e.g. "जादूगर बनने के लिए मुझे क्या करना होगा?") - report speech like "वो पूछता है कि…" is fine. Only single everyday loanwords and names may stay as Devanagari spellings. Keep the story, the order and the length. Output ONLY the corrected Hindi text.\n\nText:\n${text}`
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
    'You write cinematic scene-by-scene explanations for an animated webtoon video — a narrator reads them aloud while each comic page is shown.',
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
      ? 'Task: narrate this scene as the next beat of the story. One voiceover paragraph (3-5 sentences, ~50-90 words). Do not mention panels, pages, OCR, or formatting.'
      : 'Task: rewrite the draft into a tighter cinematic explanation (2-4 sentences): mood, action, stakes, quoted dialogue.',
  );
  if (ctx.instruction?.trim()) lines.push(`Extra instruction: ${ctx.instruction.trim()}`);
  lines.push(
    'Write the narration in HINDI (Devanagari script).',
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
 * Hindi manhwa "explanation / recap" YouTube voice: a storyteller talking
 * straight to the viewer, not a literal description of the pictures.
 */
const NARRATION_STYLE = `NARRATION STYLE - Hindi manhwa explanation video: a friendly YouTube storyteller talking straight to the viewer.
- Casual spoken Hindi in Devanagari. TRANSLATE everything into natural Hindi - when a character speaks English, say it in Hindi ("वो पूछता है कि जादूगर बनने के लिए उसे क्या करना होगा"), NEVER write English sentences or phrases in Devanagari letters (wrong: "व्हाट डू आई नीड टू डू", "यू कांट बिकम वन"). Only single everyday loanwords may stay English written in Devanagari (ग्लो अप, किंगडम, ट्विस्ट, ईज़ी, हिंट, कैरेक्टर, फाइट, सिस्टम, पावर, लिटरली, शॉक) - and names.
- Flowing, connected sentences joined by words like "लेकिन", "और इसलिए", "जिसके कारण से", "और ऊपर से", "तभी", "देखिए". Natural storytelling tense (mostly past, some present). Never robotic, never formal or literary Hindi.
- Tell the story: who the character is, what happens, why it matters, what they feel and believe. Do NOT describe pictures, panels, colours or camera. Dialogue becomes narration ("वो बताती है कि…"); at most one short quoted line.
- Build curiosity with reveals and emphasis. ONLY the very first part of a chapter may open with a hook about the whole chapter; every later part simply continues the story - no greetings, no re-introduction. End the chapter on a cliffhanger.
- CHARACTER NAMES: use a character's name ONLY if that exact name is written or spoken in the provided text/images (or is in the STORY MEMORY character list from earlier chapters), and only from the page where it is first given. Before that, call the person by what they are - "वो लड़का", "बुजुर्ग आदमी", "वो लड़की", "एक अजनबी" - never guess or invent a name. Once the text names them, use that name from then on.
- Every part continues the previous one smoothly - one story told in a single breath. Use ONLY the characters, names and events that are in the provided text/images - never invent plot, never reuse details from these instructions.`;

const STORY_BODY =
  `For EVERY page of this comic chapter, write that page's part of the story as a voiceover paragraph, 3-5 sentences (~50-90 words) — together all pages must read as ONE continuous story. Never mention panels, pages, images or formatting inside the story text. Write every story in HINDI (Devanagari script).

${NARRATION_STYLE}`;

const STORY_TASK = (n: number, pageRange?: string) =>
  `${STORY_BODY}\n\nReturn STRICT JSON — an array of exactly ${n} objects, one per page${pageRange ? ` — use page numbers ${pageRange} exactly as given` : ' in page order, page numbers 1-based'}:
[{"page": 1, "story": "..."}]
No markdown fences, no commentary, nothing outside the JSON array.`;

/** Pull the JSON array out of a possibly chatty model response. */
export function parseChapterStories(text: string): ChapterStory[] {
  const tryJson = (s: string): any => {
    try {
      return JSON.parse(s);
    } catch {
      return undefined;
    }
  };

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
  return arr
    .map((e: any) => ({
      page: Number(e?.page ?? e?.pageNumber ?? e?.order),
      story: String(e?.story ?? e?.narration ?? '').trim(),
    }))
    .filter((s) => Number.isInteger(s.page) && s.page >= 1 && s.story);
}

/**
 * Generate a cinematic story for every page of the chapter in one shot.
 * The active provider (/settings) is tried first; the other is the fallback.
 * Gemini consumes the stored PDF directly (visual); Ollama needs the pages'
 * embedded text. Throws when no provider can produce stories.
 */
export async function generateChapterStories(
  input: ChapterStoryInput
): Promise<{ stories: ChapterStory[]; provider: 'gemini' | 'ollama'; fallbackReason?: string }> {
  const n = input.pages.length;
  const context = input.seriesTitle
    ? `Series: "${input.seriesTitle}" — Chapter ${input.chapterNumber ?? ''} "${input.chapterTitle || ''}".\n\n`
    : '';
  const prompt = context + STORY_TASK(n);

  let hasText = input.pages.some((p) => (p.extractedText || '').trim());
  const chunkPrompt = (chunk: { order: number; extractedText?: string }[]) =>
    context +
    `A comic chapter's page text follows, one block per page.\n\n` +
    chunk
      .map((p) => `=== PAGE ${p.order} ===\n${(p.extractedText || '').trim() || '(no text)'}`)
      .join('\n\n') +
    `\n\n${chunk[0].order > 1 ? 'These pages CONTINUE the chapter - do not open with a hook or introduction. ' : ''}${STORY_TASK(chunk.length, `${chunk[0].order} to ${chunk[chunk.length - 1].order}`)}`;

  /**
   * Ollama: batched — local models lose track (and truncate JSON) when asked
   * for dozens of objects at once, so pages go through in chunks of 8 with
   * forced-JSON output and the real page numbers.
   */
  const OLLAMA_CHUNK = 8;
  const ollamaGenerate = async (): Promise<ChapterStory[]> => {
    const out: ChapterStory[] = [];
    for (let i = 0; i < n; i += OLLAMA_CHUNK) {
      const chunk = input.pages.slice(i, i + OLLAMA_CHUNK);
      const stories = parseChapterStories(await generateWithOllama(chunkPrompt(chunk), { format: 'json' }));
      out.push(...stories);
      // Small local models often skip pages - retry each missing page alone
      for (const p of chunk) {
        if (stories.some((s) => s.page === p.order) || !(p.extractedText || '').trim()) continue;
        try {
          const one = parseChapterStories(await generateWithOllama(chunkPrompt([p]), { format: 'json' }));
          const hit = one.find((s) => s.page === p.order) ?? (one.length === 1 ? { ...one[0], page: p.order } : undefined);
          if (hit) out.push(hit);
        } catch (e: any) {
          console.warn(`[story] ollama retry for page ${p.order} failed:`, e?.message || e);
        }
      }
    }
    return out;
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
        const stories = parseChapterStories(await generateWithGeminiPdf(prompt, input.pdfBuffer));
        if (stories.length) {
          for (const s of stories) s.story = await ensureHindi(s.story);
          return { stories, provider: 'gemini', fallbackReason: firstReason || undefined };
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
        const stories = await ollamaGenerate();
        if (stories.length) {
          for (const s of stories) s.story = await ensureHindi(s.story);
          return { stories, provider: 'ollama', fallbackReason: firstReason || undefined };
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
    'You narrate ONE scene of an animated webtoon video. The narration must match exactly what is shown and said in THIS scene.',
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
    'Task: narrate only this scene - what the characters say (as narration) and do in it. 2-4 sentences, ~40-80 words. Do not mention panels, images or formatting.',
    'Write the narration in HINDI (Devanagari script).',
    NARRATION_STYLE,
    'Output ONLY the narration text - no labels, no markdown, no preamble.'
  );
  const text = cleanNarration(await generateAIText(lines.join('\n')));
  if (!text) throw new Error('AI provider returned an empty narration');
  return ensureHindi(text);
}
