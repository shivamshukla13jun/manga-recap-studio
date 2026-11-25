import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Page } from '@/models/Page';
import { Scene } from '@/models/Scene';
import { splitStoryForSegments } from '@/lib/storySplit';
import { keptFraction } from '@/lib/video/cleanup';
import { narrationSeconds } from '@/lib/video/pacing';

export const dynamic = 'force-dynamic';

/**
 * PUT /api/chapters/[id]/pages/[pageId] - correct the AI story of one page.
 * Body: { aiStory: string, applyToScenes?: boolean }. With applyToScenes the
 * new text is re-divided across the page's scenes (narrationHi + duration from
 * word count).
 */
export async function PUT(req: NextRequest, { params }: { params: Promise<{ id: string; pageId: string }> }) {
  try {
    const { id: chapterId, pageId } = await params;
    const body = await req.json().catch(() => ({}));
    if (typeof body.aiStory !== 'string' || body.aiStory.length > 20000) {
      return NextResponse.json({ success: false, error: 'aiStory must be text (max 20000 chars)' }, { status: 400 });
    }
    const aiStory = body.aiStory.trim();

    await connectDB();
    const page = await Page.findOneAndUpdate({ _id: pageId, chapterId }, { $set: { aiStory } }, { returnDocument: 'after' });
    if (!page) return NextResponse.json({ success: false, error: 'Page not found' }, { status: 404 });

    let scenesUpdated = 0;
    if (body.applyToScenes && aiStory) {
      const scenes = await Scene.find({ chapterId, pageId }).sort({ order: 1 });
      const parts = splitStoryForSegments(aiStory, scenes.map((s) => keptFraction(s.cuts as any) || 1));
      for (let i = 0; i < scenes.length; i++) {
        scenes[i].narrationHi = parts[i] || '';
        if ((parts[i] || '').trim()) scenes[i].duration = narrationSeconds(parts[i]);
        await scenes[i].save();
        scenesUpdated++;
      }
    }
    return NextResponse.json({ success: true, data: { page, scenesUpdated } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
