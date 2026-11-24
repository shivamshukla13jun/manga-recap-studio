import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { uploadFile, deleteFile } from '@/lib/minio';
import { kokoroReachable, generateKokoroSpeech, wavDurationSeconds, fixWavHeader } from '@/lib/kokoro';

export const dynamic = 'force-dynamic';

// POST /api/scenes/[id]/tts — synthesize the scene's narration with Kokoro and
// store the WAV in MinIO as scene.audio.
// Body: { lang?: 'en' | 'hi', voice?: string, speed?: number }
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await req.json().catch(() => ({}));
    const lang = body.lang === 'hi' ? 'hi' : 'en';
    const speed = Math.min(2, Math.max(0.5, Number(body.speed) || 1));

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

    if (!(await kokoroReachable())) {
      return NextResponse.json(
        { success: false, error: 'Kokoro TTS is unreachable — start the kokoro-tts container (docker compose up -d)' },
        { status: 503 }
      );
    }

    const voice =
      typeof body.voice === 'string' && body.voice.trim()
        ? body.voice.trim()
        : lang === 'hi'
          ? 'hf_alpha'
          : 'af_heart';

    const wav = fixWavHeader(await generateKokoroSpeech(text, {
      voice,
      speed,
      langCode: lang === 'hi' ? 'h' : 'a',
    }));
    const duration = wavDurationSeconds(wav);

    const stored = await uploadFile(
      wav,
      `chapters/${scene.chapterId}/audio/${id}-tts-${Date.now()}.wav`,
      `narration-${id}.wav`,
      'audio/wav'
    );

    // Clean up the previous audio object
    if (scene.audio?.objectKey) await deleteFile(scene.audio.objectKey);

    scene.audio = {
      url: stored.url,
      objectKey: stored.objectKey,
      duration,
      format: 'wav',
      fileSize: stored.fileSize,
    } as any;
    // Fit the scene length to its voiceover so playback never cuts the audio
    if (duration > 0) scene.duration = Math.max(scene.duration || 0, Math.ceil((duration + 0.3) * 2) / 2);
    await scene.save();

    return NextResponse.json({ success: true, data: scene });
  } catch (error: any) {
    console.error('Scene TTS generation error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
