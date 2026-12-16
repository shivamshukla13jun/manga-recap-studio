import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { deleteFile } from '@/lib/minio';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/**
 * POST /api/chapters/[id]/audio-restore
 * Undo audio cleanup — swap each scene's audio back to its `audioOriginal`
 * backup and delete the cleaned object. Scenes with no backup are untouched.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    await connectDB();
    const scenes = await Scene.find({ chapterId });
    let restored = 0;
    for (const scene of scenes) {
      const orig = scene.audioOriginal?.objectKey ? scene.audioOriginal : null;
      if (!orig) continue;
      const cleanedKey = scene.audio?.objectKey;
      scene.audio = { ...orig } as any;
      scene.audioOriginal = undefined as any;
      if (cleanedKey && cleanedKey !== orig.objectKey) {
        await deleteFile(cleanedKey).catch(() => {});
      }
      await scene.save();
      restored++;
    }
    return NextResponse.json({ success: true, data: { restored } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
