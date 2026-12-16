/**
 * Series memory — every chapter remembers the chapters before it and their
 * characters. After a chapter's story is written, a short recap and its
 * characters are saved (Chapter.recap, Series.bible); the next chapter's
 * story / scene narration prompts include them, so names, relationships and
 * plot continue seamlessly. Text only (Gemini or Ollama via generateAIText).
 */
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { Series } from '@/models/Series';
import { Page } from '@/models/Page';
import { generateAIText } from '@/lib/ai';

export interface Character {
  name: string;
  description: string;
  role: string;
  firstChapter?: number;
}

export async function getKnownCharacters(seriesId: any): Promise<Character[]> {
  await connectDB();
  const series: any = await Series.findById(seriesId).lean();
  return Array.isArray(series?.bible?.characters) ? series.bible.characters : [];
}

export const formatCharacters = (chars: Character[]) =>
  chars.map((c) => `- ${c.name}${c.role ? ` (${c.role})` : ''}: ${c.description}`).join('\n');

/** Prompt block with the recaps of all EARLIER chapters + known characters ('' when none). */
export async function buildMemoryContext(chapter: { seriesId?: any; chapterNumber?: number }): Promise<string> {
  if (!chapter.seriesId) return '';
  await connectDB();
  const prev: any[] = await Chapter.find({
    seriesId: chapter.seriesId,
    chapterNumber: { $lt: chapter.chapterNumber ?? 0 },
    recap: { $nin: ['', null] },
  })
    .sort({ chapterNumber: 1 })
    .select('chapterNumber title recap')
    .lean();
  const chars = await getKnownCharacters(chapter.seriesId);
  if (!prev.length && !chars.length) return '';

  const parts: string[] = ['STORY MEMORY (from earlier chapters - keep this story and these characters consistent; use the SAME names; continue the story, never restart it):'];
  if (chars.length) parts.push('Characters so far:\n' + formatCharacters(chars));
  if (prev.length) {
    parts.push('Previously:\n' + prev.map((c) => `- Chapter ${c.chapterNumber}: ${c.recap}`).join('\n'));
  }
  return parts.join('\n\n');
}

function parseJsonObject(text: string): any {
  const a = text.indexOf('{');
  const b = text.lastIndexOf('}');
  if (a < 0 || b <= a) return null;
  try {
    return JSON.parse(text.slice(a, b + 1));
  } catch {
    return null;
  }
}

/** Everything written/spoken in the chapter's source: page text + what the vision step read. */
async function chapterSourceText(chapterId: string, pages: any[]): Promise<string> {
  const { Scene } = await import('@/models/Scene');
  const scenes: any[] = await Scene.find({ chapterId }).select('dialogue seen').lean();
  return [
    ...pages.map((p) => `${p.extractedText || ''}\n${p.extractedTextHi || ''}`),
    ...scenes.map((s) => `${s.dialogue || ''}\n${s.seen?.text || ''}`),
  ]
    .join('\n')
    .trim();
}

const escapeRe = (t: string) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** True when `name` appears as a whole word in `source` (case-insensitive). */
function nameInText(name: string, source: string): boolean {
  const n = name.trim();
  if (!n) return false;
  return new RegExp(`(^|[^\\p{L}\\p{M}])${escapeRe(n)}($|[^\\p{L}\\p{M}])`, 'iu').test(source);
}

/**
 * Save this chapter's recap + characters into the series memory.
 * A character is only remembered once its NAME is actually introduced in the
 * chapter's source text (page text / dialogue read from the scenes) - names
 * the AI merely guessed are dropped. Best-effort: returns false when the AI
 * output can't be used.
 */
/**
 * Persist a recap + characters however they were produced — the whole-chapter
 * Gemini call already returns them inside its ONE response, so saving them
 * must not cost a second request. New names are still only remembered when
 * they really appear in the chapter's source text.
 */
export async function saveChapterMemory(
  chapterId: string,
  parsed: { recap?: string; characters?: any[] } | null
): Promise<boolean> {
  await connectDB();
  const chapter: any = await Chapter.findById(chapterId).lean();
  if (!chapter) return false;
  const pages: any[] = await Page.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 }).lean();
  const source = await chapterSourceText(chapterId, pages);
  const known = chapter.seriesId ? await getKnownCharacters(chapter.seriesId) : [];
  const recap = String(parsed?.recap || '').trim();
  if (!recap) return false;
  await Chapter.findByIdAndUpdate(chapterId, { $set: { recap } });

  if (chapter.seriesId && Array.isArray(parsed?.characters)) {
    const merged = new Map<string, Character>(known.map((c) => [c.name.trim(), c]));
    for (const c of parsed.characters) {
      const name = String(c?.name || '').trim();
      if (!name) continue;
      const old = merged.get(name);
      if (!old) {
        // new name: it must really be in the source text (as written there, or in Devanagari);
        // with no source text yet (image-only chapter) names wait until the scenes have been read
        if (!source) continue;
        const spelled = String(c?.nameInSource || '').trim();
        if (!nameInText(spelled, source) && !nameInText(name, source)) continue;
      }
      merged.set(name, {
        name,
        description: String(c?.description || old?.description || '').trim(),
        role: String(c?.role || old?.role || '').trim(),
        firstChapter: old?.firstChapter ?? chapter.chapterNumber,
      });
    }
    await Series.findByIdAndUpdate(chapter.seriesId, { $set: { bible: { characters: [...merged.values()] } } });
  }
  return true;
}

export async function updateChapterMemory(chapterId: string): Promise<boolean> {
  await connectDB();
  const chapter: any = await Chapter.findById(chapterId).lean();
  if (!chapter) return false;
  const pages: any[] = await Page.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 }).lean();
  const story = pages.map((p) => (p.aiStory || '').trim()).filter(Boolean).join('\n');
  if (!story) return false;

  const source = await chapterSourceText(chapterId, pages);
  const known = chapter.seriesId ? await getKnownCharacters(chapter.seriesId) : [];
  const prompt = `Below is the Hindi story of one webtoon chapter${source ? ' and the original text (dialogue/captions) it was made from' : ''}.${
    known.length ? `\n\nCharacters already known (reuse these exact names for the same people):\n${formatCharacters(known)}` : ''
  }

Story:
"""
${story}
"""
${source ? `\nOriginal text:\n"""\n${source.slice(0, 12000)}\n"""\n` : ''}
Return STRICT JSON only:
{"recap": "<4-6 sentence Hindi recap of what happened in this chapter, with the main events and how it ends>",
 "characters": [{"name": "<name in Devanagari>", "nameInSource": "<the same name exactly as it is written in the original text>", "description": "<who they are + how they look, one short Hindi sentence>", "role": "<role e.g. hero, villain, ally>"}]}
Rules: list ONLY characters whose NAME is explicitly written or spoken in the text. Characters that are never named (e.g. "the boy", "the old man") must NOT be listed. Never guess or invent a name. No markdown, nothing outside the JSON.`;

  const parsed = parseJsonObject(await generateAIText(prompt));
  return saveChapterMemory(chapterId, parsed);
}
