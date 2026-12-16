import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { Scene } from '@/models/Scene';
import { getFileBuffer, uploadFile, deleteFile } from '@/lib/minio';
import { cleanAudioBuffer } from '@/lib/audioClean';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

const extOf = (key?: string) => (key?.split('.').pop() || 'wav').toLowerCase();

/**
 * POST /api/chapters/[id]/audio-cleanup
 * Cleans every scene's stored audio IN PLACE — same ffmpeg chain the render
 * uses (denoise → rumble cut → dead-noise gate → loudness normalize → silence
 * trim) — so mixed TTS + mic clips all land at the same level/tone.
 * Rewrites scene.audio to the cleaned WAV. Fire-and-forget; poll GET.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    await connectDB();
    const chapter = await Chapter.findById(chapterId);
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    if (chapter.audioCleanStatus === 'cleaning') {
      return NextResponse.json({ success: false, error: 'Audio cleanup already in progress' }, { status: 409 });
    }

    const scenes = await Scene.find({ chapterId }).sort({ order: 1 });
    const withAudio = scenes.filter((s) => s.audio?.objectKey);
    if (!withAudio.length) {
      return NextResponse.json({ success: false, error: 'No scenes have audio to clean' }, { status: 400 });
    }

    await Chapter.findByIdAndUpdate(chapterId, {
      $set: { audioCleanStatus: 'cleaning', audioCleanProgress: 0, audioCleanError: '' },
    });

    (async () => {
      let cleaned = 0;
      for (const scene of withAudio) {
        try {
          const key = scene.audio!.objectKey as string;
          const raw = await getFileBuffer(key);
          const { audio, duration } = await cleanAudioBuffer(raw, extOf(key));
          const stored = await uploadFile(
            audio,
            `chapters/${chapterId}/audio/${scene._id}-clean-${Date.now()}.wav`,
            `${scene._id}-clean.wav`,
            'audio/wav'
          );
          // Keep the FIRST un-cleaned audio as `audioOriginal` — the object
          // stays in MinIO so cleanup is always reversible. Later cleans
          // delete only the previous CLEANED object, never the original.
          if (!scene.audioOriginal?.objectKey) {
            scene.audioOriginal = { ...scene.audio } as any;
          }
          await deleteFile(key).catch(() => {});
          scene.audio = {
            url: stored.url,
            objectKey: stored.objectKey,
            duration,
            format: 'wav',
            fileSize: stored.fileSize,
          } as any;
          if (duration > 0) scene.duration = Math.ceil((duration + 0.3) * 2) / 2;
          await scene.save();
        } catch (err: any) {
          console.error(`[audio-clean] scene ${scene._id}:`, err?.message || err);
        }
        cleaned++;
        const pct = Math.round((cleaned / withAudio.length) * 100);
        await Chapter.findByIdAndUpdate(chapterId, { $set: { audioCleanProgress: pct } }).catch(() => {});
      }
      await Chapter.findByIdAndUpdate(chapterId, {
        $set: { audioCleanStatus: 'done', audioCleanProgress: 100 },
      }).catch(() => {});
    })().catch(async (err) => {
      console.error('[audio-clean] failed:', err?.message || err);
      await Chapter.findByIdAndUpdate(chapterId, {
        $set: { audioCleanStatus: 'error', audioCleanError: String(err?.message || err).slice(0, 500) },
      }).catch(() => {});
    });

    return NextResponse.json({ success: true, data: { status: 'cleaning', total: withAudio.length } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** GET /api/chapters/[id]/audio-cleanup — poll cleanup progress. */
export async function GET(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    await connectDB();
    const chapter = await Chapter.findById(id)
      .select('audioCleanStatus audioCleanProgress audioCleanError')
      .lean();
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    return NextResponse.json({
      success: true,
      data: {
        status: chapter.audioCleanStatus || 'idle',
        progress: chapter.audioCleanProgress || 0,
        error: chapter.audioCleanError || '',
      },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
