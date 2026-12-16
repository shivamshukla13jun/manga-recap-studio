import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Series } from '@/models/Series';
import { Chapter } from '@/models/Chapter';
import { generateAIText } from '@/lib/ai';
import { BGM_PRESETS } from '@/lib/bgm';

export const dynamic = 'force-dynamic';

/**
 * POST /api/settings/bgm/ai-pick { seriesId? }
 * AI reads the series' story (recaps) and picks the best-matching background
 * music preset + volume. Returns { presetId, label, volume, reason } — the
 * client can then Test (sample-mix) or Use it as the global track.
 */
export async function POST(req: NextRequest) {
  try {
    const { seriesId } = await req.json().catch(() => ({}));
    await connectDB();

    // Series context — title + chapter recaps give the AI the story's mood
    let context = '';
    if (seriesId) {
      const series = await Series.findById(seriesId).lean() as any;
      const chapters = await Chapter.find({ seriesId }).select('chapterNumber title recap').sort({ chapterNumber: 1 }).limit(8).lean() as any[];
      const recaps = chapters.filter((c) => c.recap).map((c) => `Ch${c.chapterNumber}: ${c.recap}`).join('\n');
      context = `Series: "${series?.title || 'Unknown'}"${series?.description ? ` — ${series.description}` : ''}\n${recaps ? `Story so far:\n${recaps}` : ''}`;
    } else {
      // No series picked — summarize ALL series so the pick fits the whole library
      const all = await Series.find().select('title description').limit(6).lean() as any[];
      context = all.map((s) => `"${s.title}"${s.description ? ` — ${s.description}` : ''}`).join('\n');
    }
    if (!context.trim()) return NextResponse.json({ success: false, error: 'No series/story found — generate stories first' }, { status: 400 });

    const presetList = BGM_PRESETS.map((p) => `- ${p.id}: ${p.label} — ${p.hint}`).join('\n');
    const prompt = `You are scoring background music for a Hindi YouTube recap video series (manhwa/manga narration over panel images).

${context}

Available music tracks:
${presetList}

Pick the ONE track whose mood best matches this story. Also pick a volume 0.05-0.40 (lower if the narration needs to dominate, higher if scenes are moody/visual).

Reply with ONLY this JSON, no other text:
{"presetId":"<id>","volume":<0.05-0.40>,"reason":"<one short line in Hinglish why this fits>"}`;

    const raw = await generateAIText(prompt);
    const m = raw.match(/\{[\s\S]*\}/);
    if (!m) throw new Error('AI did not return a pick');
    const pick = JSON.parse(m[0]);
    const preset = BGM_PRESETS.find((p) => p.id === pick.presetId);
    if (!preset) throw new Error(`AI picked unknown preset '${pick.presetId}'`);

    return NextResponse.json({
      success: true,
      data: {
        presetId: preset.id,
        label: preset.label,
        volume: Math.min(0.4, Math.max(0.05, Number(pick.volume) || 0.15)),
        reason: String(pick.reason || ''),
      },
    });
  } catch (error: any) {
    console.error('BGM AI pick error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
