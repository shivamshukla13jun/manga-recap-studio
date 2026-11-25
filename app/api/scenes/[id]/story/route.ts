import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { aiConfigured } from '@/lib/ai';
import { generateSceneStory, generateAlignedSceneNarration } from '@/lib/story';
import { sceneImageBuffer } from '@/lib/sceneImage';
import { narrationSeconds } from '@/lib/video/pacing';
import { describeScene } from '@/lib/sceneAlign';
import { buildMemoryContext, formatCharacters, getKnownCharacters } from '@/lib/memory';
import { splitStoryForSegments } from '@/lib/storySplit';
import { keptFraction } from '@/lib/video/cleanup';

export const dynamic = 'force-dynamic';

// POST /api/scenes/[id]/story — AI-write the Hindi narration for one scene.
// Uses generateAIText → only Gemini or Ollama, whichever is active in /settings.
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await req.json().catch(() => ({}));
    await connectDB();

    const scene = await Scene.findById(id);
    if (!scene) return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });

    if (!(await aiConfigured())) {
      return NextResponse.json(
        { success: false, error: 'No AI provider configured — add a Gemini key or start Ollama (see /settings)' },
        { status: 503 }
      );
    }

    const { Page } = await import('@/models/Page');
    const { Chapter } = await import('@/models/Chapter');
    const { Series } = await import('@/models/Series');

    const page = (await Page.findById(scene.pageId || '').lean().catch(() => null)) ||
      (await Page.findOne({ chapterId: scene.chapterId, order: scene.order }).lean());
    const chapter = await Chapter.findById(scene.chapterId).lean().catch(() => null);
    const series = chapter?.seriesId
      ? await Series.findById(chapter.seriesId).lean().catch(() => null)
      : null;

    // Last two narrated scenes, in order — keeps the AI voice consistent.
    const prev = await Scene.find({
      chapterId: scene.chapterId,
      order: { $lt: scene.order },
      $or: [{ narrationHi: { $nin: ['', null] } }, { narration: { $nin: ['', null] } }],
    })
      .sort({ order: -1 })
      .limit(2)
      .lean();
    const previousNarrations = prev
      .reverse()
      .map((s: any) => s.narrationHi || s.narration)
      .filter(Boolean);

    // Align mode: read THIS scene (dialogue + action) with a vision model, then
    // narrate exactly that - the page story is plot context only.
    if (body.align) {
      // align: 'see' = read the scene (vision), 'write' = narrate from what was
      // read, true = both. Splitting the two lets the studio run each model once.
      const mode = body.align === 'see' || body.align === 'write' ? body.align : 'both';
      const siblings = await Scene.find({ chapterId: scene.chapterId, pageId: scene.pageId }).sort({ order: 1 }).lean();
      const idx = Math.max(0, siblings.findIndex((x: any) => String(x._id) === String(scene._id)));

      let seen: any = (scene as any).seen;
      if (mode !== 'write' || !seen) {
        const known = chapter?.seriesId ? await getKnownCharacters(chapter.seriesId) : [];
        seen = await describeScene(await sceneImageBuffer(scene, page), formatCharacters(known));
        scene.dialogue = seen.text;
        (scene as any).seen = seen;
        scene.markModified('seen');
        if (mode === 'see') {
          await scene.save();
          return NextResponse.json({ success: true, data: scene });
        }
      }

      const memory = chapter ? await buildMemoryContext(chapter as any) : '';
      const nextSeen: any = (siblings[idx + 1] as any)?.seen;
      const narration = await generateAlignedSceneNarration({
        seriesTitle: (series as any)?.title,
        chapterTitle: chapter?.title,
        chapterNumber: chapter?.chapterNumber,
        pageStory: (page as any)?.aiStory || '',
        sceneIndexOnPage: idx + 1,
        scenesOnPage: Math.max(1, siblings.length),
        text: seen.text || '',
        action: seen.action || '',
        nextText: nextSeen?.text || (siblings[idx + 1] as any)?.dialogue || '',
        previousNarrations,
        memory,
        characters: seen.characters || [],
        newCharacters: seen.newCharacters || '',
      });
      scene.narrationHi = narration;
      scene.duration = narrationSeconds(narration);
      await scene.save();
      return NextResponse.json({ success: true, data: scene });
    }

    // No page text but the whole-chapter story exists: take this scene's
    // slice of the page story instead of calling the AI again.
    if (page && !(page.extractedText || '').trim() && (page as any).aiStory) {
      const siblings = await Scene.find({ chapterId: scene.chapterId, pageId: scene.pageId }).sort({ order: 1 }).lean();
      const idx = Math.max(0, siblings.findIndex((x: any) => String(x._id) === String(scene._id)));
      const parts = splitStoryForSegments(
        (page as any).aiStory,
        siblings.map((x: any) => keptFraction(x.cuts) || 1)
      );
      scene.narrationHi = parts[idx] || (page as any).aiStory;
      await scene.save();
      return NextResponse.json({ success: true, data: scene });
    }

    const narration = await generateSceneStory({
      seriesTitle: (series as any)?.title,
      chapterTitle: chapter?.title,
      chapterNumber: chapter?.chapterNumber,
      sceneTitle: scene.title,
      ocrText: page?.extractedText || '',
      existingNarration: scene.narrationHi || scene.narration,
      previousNarrations,
      instruction: typeof body.instruction === 'string' ? body.instruction : '',
    });

    scene.narrationHi = narration;
    await scene.save();
    return NextResponse.json({ success: true, data: scene });
  } catch (error: any) {
    console.error('Scene story generation error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
