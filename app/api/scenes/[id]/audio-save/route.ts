import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { getFileBuffer, uploadFile, deleteFile } from '@/lib/minio';
import { cleanAudioBuffer, previewCache } from '@/lib/audioClean';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

const extOf = (key?: string) => (key?.split('.').pop() || 'wav').toLowerCase();

/**
 * POST /api/scenes/[id]/audio-save
 * Persist the cleaned audio for ONE scene — uses the cached /audio-preview
 * result when present (saves exactly what the user approved), re-cleans on a
 * cache miss. Backs up the first un-cleaned clip to `audioOriginal`.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: sceneId } = await params;
    await connectDB();
    const scene = await Scene.findById(sceneId);
    if (!scene) return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });
    const key = scene.audio?.objectKey;
    if (!key) return NextResponse.json({ success: false, error: 'Scene has no audio' }, { status: 400 });

    let cleaned = previewCache.get(sceneId) || null;
    if (!cleaned) {
      const raw = await getFileBuffer(key);
      cleaned = await cleanAudioBuffer(raw, extOf(key));
    }
    previewCache.delete(sceneId);

    const stored = await uploadFile(
      cleaned.audio,
      `chapters/${scene.chapterId}/audio/${sceneId}-clean-${Date.now()}.wav`,
      `${sceneId}-clean.wav`,
      'audio/wav'
    );

    // First clean → stash the original for restore; later cleans delete only
    // the previous cleaned object, never the original.
    if (!scene.audioOriginal?.objectKey) {
      scene.audioOriginal = { ...scene.audio } as any;
    }
    await deleteFile(key).catch(() => {});

    scene.audio = {
      url: stored.url,
      objectKey: stored.objectKey,
      duration: cleaned.duration,
      format: 'wav',
      fileSize: stored.fileSize,
    } as any;
    if (cleaned.duration > 0) scene.duration = Math.ceil((cleaned.duration + 0.3) * 2) / 2;
    await scene.save();

    return NextResponse.json({ success: true, data: { audio: scene.audio, duration: scene.duration } });
  } catch (error: any) {
    console.error('Audio save error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
