'use client';

/**
 * Browser-side chapter PDF builder — assembles the user's KEPT page images
 * into a real PDF (pdf-lib), so nothing is generated on the server. The
 * result is stored on the chapter as its source document: Gemini's
 * whole-chapter story generation reads it visually, so it works for CBZ
 * uploads and page-subsets exactly as for native PDFs.
 *
 * Every page blob is rasterised through a canvas to JPEG — uniform handling
 * for png/jpg/webp sources and decent compression for image-heavy pages.
 */

const JPEG_QUALITY = 0.9;
// Downscale very tall webtoon strips so one PDF page doesn't exceed Gemini's
// practical image limits — keeps text legible while bounding request size.
const MAX_PAGE_DIM = 2400;

async function blobToJpegBytes(blob: Blob): Promise<{ bytes: Uint8Array; w: number; h: number }> {
  const bmp = await createImageBitmap(blob);
  try {
    const scale = Math.min(1, MAX_PAGE_DIM / Math.max(bmp.width, bmp.height));
    const w = Math.max(1, Math.round(bmp.width * scale));
    const h = Math.max(1, Math.round(bmp.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas 2D unavailable');
    ctx.fillStyle = '#ffffff'; // JPEG has no alpha — flatten transparency
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(bmp, 0, 0, w, h);
    const jpg = await new Promise<Blob | null>((res) => canvas.toBlob(res, 'image/jpeg', JPEG_QUALITY));
    if (!jpg) throw new Error('JPEG encode failed');
    return { bytes: new Uint8Array(await jpg.arrayBuffer()), w, h };
  } finally {
    bmp.close();
  }
}

/**
 * Build a one-image-per-page PDF from page blobs (in given order).
 * Reports progress so big chapters can show "Building PDF page n/N…".
 */
export async function buildChapterPdfBlob(
  pages: { blob: Blob }[],
  onProgress?: (done: number, total: number) => void
): Promise<Blob> {
  const { PDFDocument } = await import('pdf-lib');
  const doc = await PDFDocument.create();
  for (let i = 0; i < pages.length; i++) {
    const { bytes, w, h } = await blobToJpegBytes(pages[i].blob);
    const img = await doc.embedJpg(bytes);
    const page = doc.addPage([w, h]);
    page.drawImage(img, { x: 0, y: 0, width: w, height: h });
    onProgress?.(i + 1, pages.length);
  }
  const out = await doc.save();
  return new Blob([out.slice().buffer], { type: 'application/pdf' });
}
