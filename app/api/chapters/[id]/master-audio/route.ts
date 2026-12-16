import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { Scene } from '@/models/Scene';
import { buildMasterAudio } from '@/lib/audioClean';
import { uploadFile, deleteFile, fileUrl } from '@/lib/minio';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/**
 * POST /api/chapters/[id]/master-audio
 * Combine ALL scene voices into ONE enhanced master track for the chapter —
 * each clip is RNNoise-cleaned + vocal-enhanced + dead-air cut, then mixed at
 * its exact video offset. The render then only has to mux it onto the video
 * (stream copy) instead of encoding audio filters per segment.
 * Runs in background; progress on chapter.audioCleanStatus/audioCleanProgress.
 */
export async function POST(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    await connectDB();
    const chapter = await Chapter.findById(chapterId);
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    if (chapter.audioCleanStatus === 'cleaning') {
      return NextResponse.json({ success: false, error: 'Audio job already running' }, { status: 409 });
    }

    const scenes = await Scene.find({ chapterId }).sort({ order: 1 }).lean();
    const valid = scenes.filter((s: any) => s.image && s.imageWidth && s.imageHeight && s.audio?.objectKey);
    if (!valid.length) {
      return NextResponse.json({ success: false, error: 'No scenes with audio — generate voices first' }, { status: 400 });
    }

    await Chapter.findByIdAndUpdate(chapterId, {
      $set: { audioCleanStatus: 'cleaning', audioCleanProgress: 0, audioCleanError: 'master audio: 0%' },
    });

    buildMasterAudio(valid, (done, total) => {
      const pct = Math.round((done / Math.max(1, total)) * 90);
      Chapter.findByIdAndUpdate(chapterId, {
        $set: { audioCleanProgress: pct, audioCleanError: `master audio: ${done}/${total}` },
      }).catch(() => {});
    })
      .then(async ({ audio, duration }) => {
        const stored = await uploadFile(
          audio,
          `chapters/${chapterId}/master-audio-${Date.now()}.wav`,
          'master-audio.wav',
          'audio/wav'
        );
        const prev = await Chapter.findById(chapterId).select('masterAudio').lean() as any;
        if (prev?.masterAudio?.objectKey) await deleteFile(prev.masterAudio.objectKey).catch(() => {});
        await Chapter.findByIdAndUpdate(chapterId, {
          $set: {
            masterAudio: {
              url: fileUrl(stored.objectKey),
              objectKey: stored.objectKey,
              fileName: 'master-audio.wav',
              fileSize: stored.fileSize,
              format: 'wav',
              duration,
            },
            audioCleanStatus: 'done',
            audioCleanProgress: 100,
            audioCleanError: `master audio ready (${Math.round(duration)}s)`,
          },
        });
      })
      .catch(async (err) => {
        await Chapter.findByIdAndUpdate(chapterId, {
          $set: { audioCleanStatus: 'error', audioCleanError: `master audio failed: ${err?.message || err}` },
        }).catch(() => {});
      });

    return NextResponse.json({ success: true, data: { started: true, scenes: valid.length } });
  } catch (error: any) {
    console.error('Master audio error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** GET — current master audio info + build progress. */
export async function GET(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    await connectDB();
    const chapter = await Chapter.findById(id).select('masterAudio audioCleanStatus audioCleanProgress audioCleanError').lean() as any;
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    return NextResponse.json({
      success: true,
      data: {
        masterAudio: chapter.masterAudio || null,
        status: chapter.audioCleanStatus || 'idle',
        progress: chapter.audioCleanProgress || 0,
        message: chapter.audioCleanError || '',
      },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
