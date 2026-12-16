import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { uploadFile, deleteFile } from '@/lib/minio';
import { synthesize, getTtsConfig, providerReady, type TtsProvider } from '@/lib/tts';

export const dynamic = 'force-dynamic';

// POST /api/scenes/[id]/tts — synthesize the scene's narration with the
// active TTS provider and store the audio in MinIO as scene.audio.
// Body: { lang?: 'en' | 'hi', voice?: string, provider?: TtsProvider }
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await req.json().catch(() => ({}));
    const lang: 'hi' | 'en' = body.lang === 'hi' ? 'hi' : 'en';

    await connectDB();
    const scene = await Scene.findById(id);
    if (!scene) return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });

    const text = (lang === 'hi' ? scene.narrationHi : scene.narration)?.trim();
    if (!text) {
      return NextResponse.json(
        { success: false, error: `Scene has no ${lang === 'hi' ? 'Hindi' : 'English'} narration to speak` },
        { status: 400 }
      );
    }

    const cfg = await getTtsConfig();
    const provider: TtsProvider = (body.provider as TtsProvider) || cfg.provider;
    const voice = typeof body.voice === 'string' && body.voice.trim() ? body.voice.trim() : undefined;

    if (!(await providerReady(provider, cfg))) {
      return NextResponse.json(
        { success: false, error: `TTS provider "${provider}" is not configured or unreachable — check /settings` },
        { status: 503 }
      );
    }

    const result = await synthesize(text, { provider, voice, lang, config: cfg });

    const ext = result.format === 'wav' ? 'wav' : 'mp3';
    const mime = result.format === 'wav' ? 'audio/wav' : 'audio/mpeg';
    const stored = await uploadFile(
      result.audio,
      `chapters/${scene.chapterId}/audio/${id}-tts-${Date.now()}.${ext}`,
      `narration-${id}.${ext}`,
      mime
    );

    // Clean up the previous audio object
    if (scene.audio?.objectKey) await deleteFile(scene.audio.objectKey);

    scene.audio = {
      url: stored.url,
      objectKey: stored.objectKey,
      duration: result.duration,
      format: ext,
      fileSize: stored.fileSize,
    } as any;
    // Fit the scene length to its voiceover so playback never cuts the audio
    if (result.duration > 0) scene.duration = Math.ceil((result.duration + 0.3) * 2) / 2;
    await scene.save();

    return NextResponse.json({ success: true, data: scene });
  } catch (error: any) {
    console.error('Scene TTS generation error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
