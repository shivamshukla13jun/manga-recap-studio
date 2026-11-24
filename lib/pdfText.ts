/**
 * Server-side PDF text extraction via the pdfjs-dist legacy Node build.
 * Backfills Page.extractedText when a chapter's pages have none (older
 * uploads, or the browser extractor missed the text layer) — so the Ollama
 * story path (text-only, no vision) has something to read.
 */
export async function extractPdfPageTexts(pdf: Buffer): Promise<string[]> {
  const pdfjs: any = await import('pdfjs-dist/legacy/build/pdf.mjs');

  // Next/webpack mangles pdf.js's relative worker specifier into a bogus
  // vendor-chunks path — point it at the real file on disk instead (an
  // absolute file:// URL bypasses bundler resolution entirely).
  if (!pdfjs.GlobalWorkerOptions.workerSrc) {
    const { createRequire } = await import('module');
    const { pathToFileURL } = await import('url');
    const req = createRequire(`${process.cwd()}/package.json`);
    pdfjs.GlobalWorkerOptions.workerSrc = pathToFileURL(
      req.resolve('pdfjs-dist/legacy/build/pdf.worker.min.mjs')
    ).href;
  }

  const doc = await pdfjs.getDocument({ data: new Uint8Array(pdf), verbosity: 0 }).promise;
  const texts: string[] = [];
  try {
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i);
      const tc = await page.getTextContent();
      texts.push(
        tc.items
          .map((it: any) => it?.str || '')
          .join(' ')
          .trim()
      );
      page.cleanup?.();
    }
  } finally {
    await doc.destroy?.();
  }
  return texts;
}
