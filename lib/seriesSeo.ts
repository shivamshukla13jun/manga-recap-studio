import { connectDB } from '@/lib/mongodb';
import { Series } from '@/models/Series';
import { Chapter } from '@/models/Chapter';
import { generateAIText } from '@/lib/ai';
import { generateGeminiImage } from '@/lib/gemini';
import { uploadFile } from '@/lib/minio';

/**
 * Default copyright block appended to every description — declares the
 * voiceover is the creator's OWN voice and the panels are used under Fair Use,
 * so YouTube's Content-ID reviewers see the ownership statement up front.
 */
export const COPYRIGHT_BLOCK = [
  '——————————————————',
  '© COPYRIGHT NOTICE',
  'The narration/voiceover in this video is recorded in MY OWN VOICE, and all video editing, animation and audio mixing are done by me.',
  'All comic panels/artwork belong to their original artists and publishers. They are used under Section 107 of the Copyright Act (Fair Use) for commentary, review and recap purposes — no copyright infringement intended.',
  'If you are a rights holder with any concern, please contact me and I will respond promptly.',
].join('\n');

export interface SeriesSeo {
  titleTemplate: string; // '{n}' = chapter number, '{title}' = chapter title
  description: string;   // already includes COPYRIGHT_BLOCK
  tags: string[];
  thumbnail?: { url: string; objectKey: string; fileName: string; fileSize: number; format: string };
  generatedAt?: Date;
}

/**
 * Generate the series' YouTube SEO pack ONCE:
 *   viral title template (chapter number slots in later),
 *   description ending with the copyright block,
 *   15-25 viral tags,
 *   a Nano-Banana thumbnail branded with the series title.
 */
export async function generateSeriesSeo(seriesId: string): Promise<SeriesSeo> {
  await connectDB();
  const series = await Series.findById(seriesId).lean() as any;
  if (!series) throw new Error('Series not found');
  const chapters = await Chapter.find({ seriesId })
    .select('chapterNumber title recap')
    .sort({ chapterNumber: 1 })
    .limit(6)
    .lean() as any[];

  const story = chapters
    .map((c) => `Ch${c.chapterNumber} "${c.title}"${c.recap ? `: ${c.recap}` : ''}`)
    .join('\n');

  const raw = await generateAIText(`You are a YouTube growth expert for webtoon/manga Hindi recap channels. Create ONE reusable SEO pack for this whole series — it will be used for EVERY chapter upload, so write a title TEMPLATE.

Series: "${series.title}"${series.alternativeTitle ? ` (aka ${series.alternativeTitle})` : ''}
Genres: ${(series.genres || []).join(', ') || 'action/fantasy'}
Description: ${series.description || '(none)'}
Chapters so far:
${story || '(none yet)'}

Return ONLY this JSON, no markdown:
{
  "titleTemplate": "viral high-CTR title ≤95 chars CONTAINING the literal placeholder {n} where the chapter number goes — e.g. '${series.title} Chapter {n} ... '. Use power words + the series name.",
  "description": "engaging series description 300-600 chars: hook first line with the series name + 'recap in Hindi', then what the story is about, then 'Subscribe for daily chapter recaps'. NO hashtags inside (they're added separately). Do NOT include chapter numbers.",
  "tags": ["18-25 viral tags: series name variants, 'manhwa recap hindi', 'webtoon hindi', 'manga recap', genre tags, 'webtoon explained', 'manhwa story hindi' style terms"]
}`);

  const m = raw.match(/\{[\s\S]*\}/);
  if (!m) throw new Error('AI did not return SEO JSON');
  const parsed = JSON.parse(m[0]);

  // Nano Banana thumbnail — viral style, series title on it
  let thumbnail: SeriesSeo['thumbnail'];
  try {
    const imgBuf = await generateGeminiImage(
      `YouTube thumbnail for a manhwa recap video series called "${series.title}". ` +
      `Dramatic anime/manhwa art style, high contrast, glowing rim lighting, shocked hero face or epic action pose filling most of the frame. ` +
      `Bold readable text "${series.title.toUpperCase()}" in big letters + smaller text "HINDI RECAP". ` +
      `Dark cinematic background, vibrant red/orange accent glow, 16:9 landscape composition, clickbait energy, professional YouTube thumbnail.`
    );
    const stored = await uploadFile(imgBuf, `series/${seriesId}/yt-thumb-${Date.now()}.png`, 'youtube-thumbnail.png', 'image/png');
    thumbnail = {
      url: stored.url, objectKey: stored.objectKey,
      fileName: 'youtube-thumbnail.png', fileSize: stored.fileSize, format: 'png',
    };
  } catch (e) {
    console.warn('Thumbnail generation failed (SEO still saved):', (e as any)?.message || e);
  }

  const seo: SeriesSeo = {
    titleTemplate: String(parsed.titleTemplate || `${series.title} Chapter {n} — Hindi Recap`).slice(0, 100),
    description: `${String(parsed.description || `${series.title} — animated recap series in Hindi.`).slice(0, 4400)}\n\n${COPYRIGHT_BLOCK}`,
    tags: Array.isArray(parsed.tags) ? parsed.tags.map(String).slice(0, 40) : [series.title, 'manhwa recap hindi', 'webtoon hindi'],
    thumbnail,
    generatedAt: new Date(),
  };
  return seo;
}
