/**
 * Ollama-vision transcription of a comic page — reads speech bubbles and
 * captions ONLY (no storytelling), so Ollama's text models have real text
 * for the whole-chapter story. Tall webtoon pages are sliced into
 * near-square strips, because vision models downscale to ~square input.
 */
import sharp from 'sharp';
import { generateWithOllamaVision } from '@/lib/ollama';

const PROMPT =
  'Transcribe ALL text in this comic image: speech bubbles, thoughts, captions and sound effects, in reading order (top to bottom). Output ONLY the text, one line per bubble — do not describe the image, do not translate, do not add commentary. If there is no text, output exactly: NONE';

const MAX_SLICES = 14;

export async function transcribePageImage(src: Buffer): Promise<string> {
  const meta = await sharp(src).metadata();
  const w = meta.width || 0;
  const h = meta.height || 0;
  if (!w || !h) return '';

  const sliceH = Math.max(1, Math.round(w * 1.1));
  const count = Math.min(MAX_SLICES, Math.max(1, Math.ceil(h / sliceH)));
  const step = Math.ceil(h / count);

  const lines: string[] = [];
  for (let i = 0; i < count; i++) {
    const top = i * step;
    const height = Math.min(step, h - top);
    if (height < 40) continue;
    const jpg = await sharp(src)
      .extract({ left: 0, top, width: w, height })
      .flatten({ background: '#ffffff' })
      .resize({ width: 896, height: 1100, fit: 'inside', withoutEnlargement: true })
      .jpeg({ quality: 85 })
      .toBuffer();
    const out = (await generateWithOllamaVision(PROMPT, [jpg.toString('base64')])).trim();
    if (out && !/^\W*(none|no text)\W*$/i.test(out)) lines.push(out);
  }
  return lines.join('\n');
}
