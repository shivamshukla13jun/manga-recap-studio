import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { Page } from '@/models/Page';
import { Scene } from '@/models/Scene';
import { Series } from '@/models/Series';
import { getFileBuffer } from '@/lib/minio';
import { aiConfigured } from '@/lib/ai';
import { generateChapterStories } from '@/lib/story';
import { splitStoryForSegments } from '@/lib/storySplit';
import { narrationSeconds } from '@/lib/video/pacing';
import { buildMemoryContext, saveChapterMemory, updateChapterMemory } from '@/lib/memory';
import { keptFraction } from '@/lib/video/cleanup';

export const dynamic = 'force-dynamic';

/**
 * POST /api/chapters/[id]/generate-stories — feed the ENTIRE chapter to the
 * active AI provider in one call and get a cinematic story per page.
 *
 * Gemini reads the stored PDF visually (POST .../document first — the series
 * upload flow does it automatically); Ollama reads the pages' embedded text.
 * Stories are stored on Page.aiStory and pushed onto matching scenes as
 * narration. Body: { overwrite?: boolean } — also replace narration that
 * already exists.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    const body = await req.json().catch(() => ({}));
    const overwrite = Boolean(body.overwrite);

    await connectDB();
    const chapter = await Chapter.findById(chapterId).lean();
    if (!chapter) {
      return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    }
    if (!(await aiConfigured())) {
      return NextResponse.json(
        { success: false, error: 'No AI provider configured — add a Gemini key or start Ollama (see /settings)' },
        { status: 503 }
      );
    }

    const pages = await Page.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 }).lean();
    if (!pages.length) {
      return NextResponse.json({ success: false, error: 'No pages found for this chapter' }, { status: 404 });
    }

    // Source PDF stored at upload time — required for the Gemini path.
    let pdfBuffer: Buffer | null = null;
    const pdfKey = (chapter.originalCbz as any)?.objectKey;
    if (pdfKey && /\.pdf$/i.test(pdfKey)) {
      pdfBuffer = await getFileBuffer(pdfKey).catch(() => null);
    }

    // Ollama is text-only — if any page lacks embedded text, extract it
    // server-side from the stored PDF so the Ollama path isn't skipped.
    if (pdfBuffer && pages.some((p) => !(p.extractedText || '').trim())) {
      try {
        const { extractPdfPageTexts } = await import('@/lib/pdfText');
        const texts = await extractPdfPageTexts(pdfBuffer);
        for (const p of pages) {
          const t = texts[(p.order || 1) - 1];
          if (t && !(p.extractedText || '').trim()) {
            (p as any).extractedText = t;
            Page.findByIdAndUpdate(p._id, { $set: { extractedText: t } }).catch(() => {});
          }
        }
      } catch (e: any) {
        console.warn('[generate-stories] server-side PDF text extraction failed:', e?.message || e);
      }
    }

    // Image-only chapters (CBZ / client-built PDFs have no text layer): whenever
    // the Ollama text path is reached - selected OR as the fallback after Gemini
    // failed/hit its quota - its vision model first transcribes each page's
    // bubbles. Cached on Page.extractedText so it only ever runs once.
    const ensureText = async () => {
      const { transcribePageImage } = await import('@/lib/pageOcr');
      for (const p of pages) {
        if ((p.extractedText || '').trim()) continue;
        const key = (p.publicId || '').trim() || ((p.originalUrl || '').match(/\/api\/files\/(.+?)(?:\?|$)/)?.[1] ?? '');
        if (!key) continue;
        try {
          const t = (await transcribePageImage(await getFileBuffer(decodeURIComponent(key)))).trim();
          if (t) {
            (p as any).extractedText = t;
            await Page.findByIdAndUpdate(p._id, { $set: { extractedText: t, ocrProvider: 'ollama-vision' } });
          }
        } catch (e: any) {
          console.warn(`[generate-stories] vision transcription failed for page ${p.order}:`, e?.message || e);
        }
      }
      return pages.map((p) => ({ order: p.order, extractedText: p.extractedText }));
    };

    const series = chapter.seriesId ? await Series.findById(chapter.seriesId).lean().catch(() => null) : null;

    const { stories, provider, fallbackReason, memory } = await generateChapterStories({
      pages: pages.map((p) => ({ order: p.order, extractedText: p.extractedText })),
      pdfBuffer,
      seriesTitle: (series as any)?.title,
      chapterTitle: chapter.title,
      chapterNumber: chapter.chapterNumber,
      memory: await buildMemoryContext(chapter as any),
      ensureText,
    });
    if (!stories.length) {
      return NextResponse.json({ success: false, error: 'AI returned no stories' }, { status: 502 });
    }

    let scenesUpdated = 0;
    let pagesUpdated = 0;
    for (const s of stories) {
      const page = pages.find((p) => p.order === s.page);
      if (!page) continue;
      pagesUpdated++;
      await Page.findByIdAndUpdate(page._id, { $set: { aiStory: s.story } });

      // A tall page may have been split into several detected scenes — the
      // page story is distributed across all of them (proportional to the
      // image slice each scene keeps). Stories are Hindi → narrationHi.
      let pageScenes = await Scene.find({ chapterId, pageId: String(page._id) }).sort({ order: 1 });
      if (!pageScenes.length) pageScenes = await Scene.find({ chapterId, order: page.order }).sort({ order: 1 });
      const weights = pageScenes.map((sc) => keptFraction(sc.cuts as any) || 1);
      const parts = splitStoryForSegments(s.story, weights);
      for (let i = 0; i < pageScenes.length; i++) {
        const scene = pageScenes[i];
        if (overwrite || !(scene.narrationHi || '').trim()) {
          scene.narrationHi = parts[i] || '';
          if ((parts[i] || '').trim()) scene.duration = narrationSeconds(parts[i]);
          await scene.save();
          scenesUpdated++;
        }
      }
    }

    // Remember this chapter (recap + characters) for the chapters that follow.
    // Gemini's single response already carries them — only spend a second AI
    // request on the dedicated memory pass when the model omitted them.
    const memoryUpdated = await (memory?.recap
      ? saveChapterMemory(chapterId, memory)
      : updateChapterMemory(chapterId)
    ).catch((e) => {
      console.warn('[generate-stories] memory update failed:', e?.message || e);
      return false;
    });

    return NextResponse.json({
      success: true,
      data: { stories: stories.length, pagesUpdated, scenesUpdated, provider, fallbackReason, memoryUpdated },
    });
  } catch (error: any) {
    console.error('Chapter story generation error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
