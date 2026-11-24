import { connectDB } from '@/lib/mongodb';
import { OcrJob } from '@/models/OcrJob';
import { Chapter } from '@/models/Chapter';
import { Page } from '@/models/Page';
import { Scene } from '@/models/Scene';
import { translateText } from '@/lib/translate';

/**
 * Runs an OcrJob document to completion — the only remaining stage is
 * 'translate': Page.extractedText → AI → Page.extractedTextHi + first-scene
 * narrationHi. (Page text itself comes from PDF uploads' embedded text.)
 *
 * Resumable by default: pages that already have Hindi text are skipped, so
 * restarting after a reload only processes what's still pending.
 * `overwriteScenes` = re-run everything; `failedOrders` retry = failed pages only.
 */
export async function runOcrJob(jobId: string) {
  await connectDB();
  const job = await OcrJob.findOne({ jobId });
  if (!job) throw new Error(`OcrJob ${jobId} not found`);

  job.status = 'running';
  job.attempts += 1;
  job.startedAt = new Date();
  job.error = '';
  await job.save();

  try {
    const chapter = await Chapter.findById(job.chapterId);
    if (!chapter) throw new Error(`Chapter ${job.chapterId} not found`);

    const pages: any[] = await Page.find({ chapterId: job.chapterId, status: { $ne: 'deleted' } })
      .sort({ order: 1 })
      .lean();

    const overwrite = job.overwriteScenes;
    // Retries only re-process the orders that previously failed.
    const retryOnly = job.failedOrders && job.failedOrders.length > 0 ? new Set(job.failedOrders) : null;

    // Translate only applies to pages that actually have text — the AI story
    // when present (it's what the scene narrates), else the raw page text.
    const eligible = pages.filter((p) => (((p as any).aiStory || p.extractedText) || '').trim());
    const isPending = (p: any) => !(p.extractedTextHi || '').trim();

    // totalPages = what this run will actually process, so progress reads "done/pending"
    if (!retryOnly) {
      job.totalPages = overwrite ? eligible.length : eligible.filter(isPending).length;
      job.donePages = 0;
    }
    await job.save();

    const failedOrders: number[] = [];
    let done = 0;

    for (let idx = 0; idx < eligible.length; idx++) {
      const p = eligible[idx];
      const order = p.order ?? idx + 1;

      if (retryOnly && !retryOnly.has(order)) continue;
      if (!retryOnly && !overwrite && !isPending(p)) continue;

      try {
        const first: any = await Scene.findOne({ chapterId: job.chapterId, 'meta.pageOrders': order })
          .sort({ order: 1 })
          .lean();

        // Prefer raw page text — aiStory is already generated in Hindi.
        const en = (p.extractedText || (p as any).aiStory || '').trim();
        const hi = await translateText(en, 'hi');
        if (!hi) throw new Error('Translation returned empty text');

        await Page.findByIdAndUpdate(p._id, {
          $set: { extractedTextHi: hi },
        });
        if (first) {
          const cur = await Scene.findById(first._id);
          if (cur && (overwrite || !cur.narrationHi)) {
            cur.narrationHi = hi;
            await cur.save();
          }
        }
        done++;
      } catch (e: any) {
        failedOrders.push(order);
        console.warn(`[translate] Page ${order} failed:`, e?.message || e);
      }

      job.donePages = done;
      job.failedOrders = failedOrders;
      await job.save();
    }

    job.finishedAt = new Date();
    job.failedOrders = failedOrders;
    job.donePages = done;
    if (failedOrders.length > 0) {
      job.status = 'failed';
      job.error = `${failedOrders.length} page(s) failed translate`;
    } else {
      job.status = 'done';
      job.error = '';
    }
    await job.save();

    return { done, failed: failedOrders.length, failedOrders };
  } catch (err: any) {
    job.status = 'failed';
    job.error = err?.message || 'Translate job failed';
    job.finishedAt = new Date();
    await job.save();
    throw err;
  }
}
