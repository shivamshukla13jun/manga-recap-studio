import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { getFileBuffer } from '@/lib/minio';
import { cleanAudioBuffer, previewCache } from '@/lib/audioClean';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

const extOf = (key?: string) => (key?.split('.').pop() || 'wav').toLowerCase();

/**
 * GET /api/scenes/[id]/audio-preview
 * Dry-run audio cleanup on one scene — returns the cleaned WAV as a stream
 * WITHOUT saving anything. Lets the studio play cleaned-vs-original.
 */
export async function GET(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: sceneId } = await params;
    await connectDB();
    const scene = await Scene.findById(sceneId);
    if (!scene) return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });
    const key = scene.audio?.objectKey;
    if (!key) return NextResponse.json({ success: false, error: 'Scene has no audio' }, { status: 400 });

    const raw = await getFileBuffer(key);
    const cleaned = await cleanAudioBuffer(raw, extOf(key));
    // Stash so /audio-save can persist exactly what the user heard
    previewCache.set(sceneId, cleaned);

    return new NextResponse(new Uint8Array(cleaned.audio), {
      headers: {
        'Content-Type': 'audio/wav',
        'Cache-Control': 'no-store',
      },
    });
  } catch (error: any) {
    console.error('Audio preview error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
