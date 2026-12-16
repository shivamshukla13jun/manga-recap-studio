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
export const runtime = 'nodejs';

/**
 * POST /api/series/[id]/generate-stories
 * Body: { chapterIds: string[], overwrite?: boolean }
 *
 * Generates stories for multiple chapters SEQUENTIALLY — one after another,
 * so each chapter's memory (recap + characters) is available to the next.
 * Streams NDJSON progress so the client can show real-time status.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id: seriesId } = await params;
  const body = await req.json().catch(() => ({}));
  const chapterIds: string[] = Array.isArray(body.chapterIds) ? body.chapterIds : [];
  const overwrite = Boolean(body.overwrite);

  if (!chapterIds.length) {
    return NextResponse.json({ success: false, error: 'No chapters selected' }, { status: 400 });
  }

  await connectDB();

  const series = await Series.findById(seriesId).lean();
  if (!series) return NextResponse.json({ success: false, error: 'Series not found' }, { status: 404 });

  if (!(await aiConfigured())) {
    return NextResponse.json(
      { success: false, error: 'No AI provider configured — add a Gemini key or start Ollama (see /settings)' },
      { status: 503 }
    );
  }

  // Validate all chapters exist and belong to this series
  const chapters = await Chapter.find({ _id: { $in: chapterIds }, seriesId }).sort({ chapterNumber: 1 }).lean();
  if (!chapters.length) {
    return NextResponse.json({ success: false, error: 'No valid chapters found for this series' }, { status: 404 });
  }

  // Stream NDJSON progress
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    async start(controller) {
      const send = (obj: Record<string, unknown>) => {
        controller.enqueue(encoder.encode(JSON.stringify(obj) + '\n'));
      };

      send({ type: 'start', total: chapters.length });

      for (let idx = 0; idx < chapters.length; idx++) {
        const chapter = chapters[idx];
        const chapterId = String(chapter._id);
        send({ type: 'chapter_start', idx, chapterId, title: chapter.title, chapterNumber: chapter.chapterNumber });

        try {
          const pages = await Page.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 }).lean();
          if (!pages.length) {
            send({ type: 'chapter_skip', idx, chapterId, reason: 'No pages' });
            continue;
          }

          // Source PDF
          let pdfBuffer: Buffer | null = null;
          const pdfKey = (chapter.originalCbz as any)?.objectKey;
          if (pdfKey && /\.pdf$/i.test(pdfKey)) {
            pdfBuffer = await getFileBuffer(pdfKey).catch(() => null);
          }

          // Extract text from PDF if missing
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
            } catch { /* continue without text */ }
          }

          // Vision fallback for image-only pages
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
              } catch { /* skip */ }
            }
            return pages.map((p) => ({ order: p.order, extractedText: p.extractedText }));
          };

          send({ type: 'chapter_generating', idx, chapterId });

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
            send({ type: 'chapter_error', idx, chapterId, error: 'AI returned no stories' });
            continue;
          }

          // Save stories to pages and scenes
          let scenesUpdated = 0;
          let pagesUpdated = 0;
          for (const s of stories) {
            const page = pages.find((p) => p.order === s.page);
            if (!page) continue;
            pagesUpdated++;
            await Page.findByIdAndUpdate(page._id, { $set: { aiStory: s.story } });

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

          // Save memory for next chapter
          await (memory?.recap
            ? saveChapterMemory(chapterId, memory)
            : updateChapterMemory(chapterId)
          ).catch(() => {});

          send({
            type: 'chapter_done', idx, chapterId, provider, fallbackReason,
            stories: stories.length, pagesUpdated, scenesUpdated,
          });
        } catch (err: any) {
          console.error(`[series-stories] Chapter ${chapter.chapterNumber} failed:`, err?.message || err);
          send({ type: 'chapter_error', idx, chapterId, error: String(err?.message || err).slice(0, 300) });
        }
      }

      send({ type: 'done' });
      controller.close();
    },
  });

  return new Response(stream, {
    headers: {
      'Content-Type': 'application/x-ndjson',
      'Cache-Control': 'no-cache',
      'Transfer-Encoding': 'chunked',
    },
  });
}
