import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { Scene } from '@/models/Scene';
import { Setting } from '@/models/Setting';
import { renderWithFFmpeg } from '@/lib/video/ffmpegRender';
import { deleteFile } from '@/lib/minio';
import type { Aspect } from '@/lib/video/camera';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/**
 * POST /api/chapters/[id]/render — start a background FFmpeg render.
 * Body: { aspect?: '16:9' | '9:16' }
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    const body = await req.json().catch(() => ({}));
    const aspect: Aspect = body.aspect === '16:9' ? '16:9' : '9:16';

    await connectDB();
    const chapter = await Chapter.findById(chapterId);
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });

    if (chapter.renderStatus === 'rendering') {
      return NextResponse.json({ success: false, error: 'Render already in progress' }, { status: 409 });
    }

    const scenes = await Scene.find({ chapterId }).sort({ order: 1 }).lean();
    if (!scenes.length) {
      return NextResponse.json({ success: false, error: 'No scenes — add pages to video in Studio first' }, { status: 400 });
    }

    // Delete previous render if exists
    if (chapter.renderVideo?.objectKey) {
      deleteFile(chapter.renderVideo.objectKey).catch(() => {});
    }

    // Mark rendering
    await Chapter.findByIdAndUpdate(chapterId, {
      $set: { renderStatus: 'rendering', renderProgress: 0, renderError: '' },
      $unset: { renderVideo: 1 },
    });

    // Global background music (one track for every series/chapter)
    const bgmDoc = await Setting.findOne({ name: 'bgm' }).lean() as any;

    // Fire-and-forget background render
    renderWithFFmpeg(scenes, {
      chapterId,
      aspect,
      bgm: bgmDoc?.value?.objectKey
        ? { objectKey: bgmDoc.value.objectKey, volume: bgmDoc.value.volume ?? 0.15 }
        : undefined,
      masterAudio: chapter.masterAudio?.objectKey
        ? { objectKey: chapter.masterAudio.objectKey }
        : undefined,
      onProgress: (pct) => {
        Chapter.findByIdAndUpdate(chapterId, { $set: { renderProgress: pct } }).catch(() => {});
      },
    })
      .then(async (result) => {
        await Chapter.findByIdAndUpdate(chapterId, {
          $set: {
            renderStatus: 'done',
            renderProgress: 100,
            renderVideo: {
              url: result.url,
              objectKey: result.objectKey,
              fileName: result.objectKey.split('/').pop(),
              fileSize: result.fileSize,
              format: 'mp4',
              mimeType: 'video/mp4',
            },
          },
        });
      })
      .catch(async (err) => {
        console.error('[render] FFmpeg render failed:', err?.message || err);
        await Chapter.findByIdAndUpdate(chapterId, {
          $set: { renderStatus: 'error', renderError: String(err?.message || err).slice(0, 500) },
        }).catch(() => {});
      });

    return NextResponse.json({ success: true, data: { status: 'rendering' } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** GET /api/chapters/[id]/render — poll render status / get download URL. */
export async function GET(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    await connectDB();
    const chapter = await Chapter.findById(id).select('renderStatus renderProgress renderError renderVideo').lean();
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });

    return NextResponse.json({
      success: true,
      data: {
        status: chapter.renderStatus || 'idle',
        progress: chapter.renderProgress || 0,
        error: chapter.renderError || '',
        video: chapter.renderVideo || null,
      },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
