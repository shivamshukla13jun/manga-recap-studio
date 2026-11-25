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

/**
 * Save this chapter's recap + characters into the series memory.
 * Best-effort: returns false when the AI output can't be used.
 */
export async function updateChapterMemory(chapterId: string): Promise<boolean> {
  await connectDB();
  const chapter: any = await Chapter.findById(chapterId).lean();
  if (!chapter) return false;
  const pages: any[] = await Page.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 }).lean();
  const story = pages.map((p) => (p.aiStory || '').trim()).filter(Boolean).join('\n');
  if (!story) return false;

  const known = chapter.seriesId ? await getKnownCharacters(chapter.seriesId) : [];
  const prompt = `Below is the Hindi story of one webtoon chapter.${
    known.length ? `\n\nCharacters already known (reuse these exact names for the same people):\n${formatCharacters(known)}` : ''
  }

Story:
"""
${story}
"""

Return STRICT JSON only:
{"recap": "<4-6 sentence Hindi recap of what happened in this chapter, with the main events and how it ends>",
 "characters": [{"name": "<name in Devanagari>", "description": "<who they are + how they look, one short Hindi sentence>", "role": "<role e.g. hero, villain, ally>"}]}
Include only characters that appear in this story. No markdown, nothing outside the JSON.`;

  const parsed = parseJsonObject(await generateAIText(prompt));
  const recap = String(parsed?.recap || '').trim();
  if (!recap) return false;
  await Chapter.findByIdAndUpdate(chapterId, { $set: { recap } });

  if (chapter.seriesId && Array.isArray(parsed.characters)) {
    const merged = new Map<string, Character>(known.map((c) => [c.name.trim(), c]));
    for (const c of parsed.characters) {
      const name = String(c?.name || '').trim();
      if (!name) continue;
      const old = merged.get(name);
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
