import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/**
 * POST /api/chapters/[id]/remove-audioless
 * Deletes every scene that has no audio stored, then renumbers the survivors.
 * Use after voice generation/recording to drop scenes that would be silent.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    await connectDB();

    const scenes = await Scene.find({ chapterId }).sort({ order: 1 }).select('_id order audio');
    const audioless = scenes.filter((s) => !s.audio?.objectKey);
    if (!audioless.length) {
      return NextResponse.json({ success: true, data: { removed: 0, remaining: scenes.length } });
    }

    await Scene.deleteMany({ _id: { $in: audioless.map((s) => s._id) } });

    // Renumber remaining scenes 1..N
    const kept = await Scene.find({ chapterId }).sort({ order: 1 }).select('_id order');
    for (let i = 0; i < kept.length; i++) {
      if (kept[i].order !== i + 1) {
        await Scene.updateOne({ _id: kept[i]._id }, { $set: { order: i + 1 } });
      }
    }

    return NextResponse.json({
      success: true,
      data: { removed: audioless.length, remaining: kept.length },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
