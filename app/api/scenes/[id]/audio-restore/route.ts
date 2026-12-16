import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { deleteFile } from '@/lib/minio';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/** POST /api/scenes/[id]/audio-restore — swap this scene back to audioOriginal. */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: sceneId } = await params;
    await connectDB();
    const scene = await Scene.findById(sceneId);
    if (!scene) return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });
    const orig = scene.audioOriginal?.objectKey ? scene.audioOriginal : null;
    if (!orig) return NextResponse.json({ success: false, error: 'No original backup' }, { status: 400 });

    const cleanedKey = scene.audio?.objectKey;
    scene.audio = { ...orig } as any;
    scene.audioOriginal = undefined as any;
    if (cleanedKey && cleanedKey !== orig.objectKey) {
      await deleteFile(cleanedKey).catch(() => {});
    }
    await scene.save();
    return NextResponse.json({ success: true, data: { audio: scene.audio } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
