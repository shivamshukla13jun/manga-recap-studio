/**
 * Server-side: the exact image a detected scene shows (its kept segments of
 * the page image, after cuts), downsized for vision models, as a JPEG.
 */
import sharp from 'sharp';
import { getFileBuffer } from '@/lib/minio';
import { keptSegments, normalizeCropX } from '@/lib/video/cleanup';

function keyFromUrl(url?: string): string {
  const m = (url || '').match(/\/api\/files\/(.+?)(?:\?|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

export async function sceneImageBuffer(scene: any, page?: any): Promise<Buffer> {
  const key = keyFromUrl(scene.image) || keyFromUrl(page?.editedUrl) || page?.publicId || '';
  if (!key) throw new Error('Scene image is not stored in MinIO');
  const src = await getFileBuffer(key);
  const meta = await sharp(src).metadata();
  const w = meta.width || 0;
  const h = meta.height || 0;
  if (!w || !h) throw new Error('Could not read scene image');

  const cx = normalizeCropX(scene.cropX);
  const x0 = Math.min(w - 1, Math.round(cx.left * w));
  const keptW = Math.min(w - x0, Math.max(1, Math.round(w * (1 - cx.left - cx.right))));

  const parts: Buffer[] = [];
  const sr = scene.sourceRange;
  const segs =
    sr && Number.isFinite(sr.top) && Number.isFinite(sr.bottom) && sr.bottom > sr.top
      ? [{ start: sr.top, end: sr.bottom, offset: 0 }]
      : keptSegments(scene.cuts);
  for (const seg of segs) {
    const top = Math.max(0, Math.min(h - 1, Math.round(seg.start * h)));
    const height = Math.min(h - top, Math.max(1, Math.round((seg.end - seg.start) * h)));
    parts.push(await sharp(src).extract({ left: x0, top, width: keptW, height }).toBuffer());
  }
  let img = parts[0] ?? src;
  if (parts.length > 1) {
    const metas = await Promise.all(parts.map((b) => sharp(b).metadata()));
    const total = metas.reduce((s, m) => s + (m.height || 0), 0);
    let y = 0;
    img = await sharp({ create: { width: keptW, height: total, channels: 3, background: '#ffffff' } })
      .composite(
        parts.map((input, i) => {
          const top = y;
          y += metas[i].height || 0;
          return { input, top, left: 0 };
        })
      )
      .png()
      .toBuffer();
  }
  return sharp(img)
    .flatten({ background: '#ffffff' })
    .resize({ width: 1000, height: 1400, fit: 'inside', withoutEnlargement: true })
    .jpeg({ quality: 85 })
    .toBuffer();
}
