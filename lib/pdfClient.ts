/**
 * Client-side PDF extraction — runs in the browser.
 * Renders each PDF page to a PNG via pdf.js and also pulls the embedded
 * text layer, so born-digital PDFs skip OCR entirely (text is sent with the
 * page upload and stored as extractedText).
 *
 * The pdf.js worker is served as a static asset (public/pdf.worker.min.mjs,
 * copied from pdfjs-dist/build — keep in sync when upgrading the package).
 */

export interface PdfPage {
  index: number;    // 0-based
  order: number;    // 1-based page number sent to the API
  fileName: string;
  blob: Blob;
  size: number;
  /** Embedded text layer — empty for scanned/image-only pages. */
  text: string;
}

/** Render width to aim for — enough for sharp video frames without huge PNGs. */
const TARGET_WIDTH = 1600;
const MAX_SCALE = 3;

export async function extractPdfInBrowser(
  file: File,
  onProgress?: (done: number, total: number) => void
): Promise<PdfPage[]> {
  const pdfjs = await import('pdfjs-dist');
  if (typeof window !== 'undefined') {
    pdfjs.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.mjs';
  }

  const task = pdfjs.getDocument({ data: await file.arrayBuffer() });
  const doc = await task.promise;
  const pages: PdfPage[] = [];

  try {
    for (let n = 1; n <= doc.numPages; n++) {
      const page = await doc.getPage(n);

      // Pull the embedded text layer (reading order).
      let text = '';
      try {
        const tc = await page.getTextContent();
        let lastY: number | null = null;
        const parts: string[] = [];
        for (const item of tc.items as any[]) {
          const str = item.str || '';
          if (!str) continue;
          const y = item.transform?.[5];
          // New line when the baseline moves — keeps dialogue lines separate.
          if (lastY !== null && y != null && Math.abs(y - lastY) > 2) parts.push('\n');
          else if (parts.length && !parts[parts.length - 1].endsWith('\n') && !item.hasEOL) parts.push(' ');
          parts.push(str);
          if (item.hasEOL) parts.push('\n');
          if (y != null) lastY = y;
        }
        text = parts.join('').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
      } catch {
        // No text layer — page can still go through OCR later
      }

      // Render to PNG — scale up so the frame stays crisp in video.
      const base = page.getViewport({ scale: 1 });
      const scale = Math.min(MAX_SCALE, TARGET_WIDTH / base.width);
      const viewport = page.getViewport({ scale });
      const canvas = document.createElement('canvas');
      canvas.width = Math.ceil(viewport.width);
      canvas.height = Math.ceil(viewport.height);
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('Canvas 2D unavailable');
      await page.render({ canvas, canvasContext: ctx, viewport }).promise;

      const blob = await new Promise<Blob>((resolve, reject) =>
        canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('PNG encode failed'))), 'image/png')
      );
      canvas.width = canvas.height = 0; // release the bitmap

      pages.push({
        index: pages.length,
        order: n,
        fileName: `page-${String(n).padStart(3, '0')}.png`,
        blob,
        size: blob.size,
        text,
      });
      onProgress?.(n, doc.numPages);
    }
  } finally {
    task.destroy();
  }
  return pages;
}
