import { NextRequest, NextResponse } from 'next/server';
import { updateChapterMemory } from '@/lib/memory';

export const dynamic = 'force-dynamic';

/**
 * POST /api/chapters/[id]/memory - (re)build this chapter's memory: recap +
 * characters whose names really appear in the chapter's text. Called after
 * story generation, scene reading and story edits.
 */
export async function POST(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const updated = await updateChapterMemory(id);
    return NextResponse.json({ success: true, data: { updated } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
