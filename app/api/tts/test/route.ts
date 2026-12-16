import { NextRequest, NextResponse } from 'next/server';
import { synthesize, getTtsConfig, type TtsProvider } from '@/lib/tts';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

const SAMPLE_HI = 'तो भाई, आज हम बात करेंगे एक ऐसी story की जो literally insane है। imagine करो एक ऐसा लड़का जिसकी power next level होती है।';
const SAMPLE_EN = 'So today we are going to talk about a story that is literally insane. Imagine a guy whose power is next level.';

/**
 * POST /api/tts/test — synthesize a short sample with any provider.
 * Body: { provider?: TtsProvider, voice?: string, lang?: 'hi' | 'en', text?: string }
 * Returns the audio binary (MP3 or WAV) for in-browser playback.
 */
export async function POST(req: NextRequest) {
  try {
    const body = await req.json().catch(() => ({}));
    const provider = (body.provider || undefined) as TtsProvider | undefined;
    const voice = body.voice || undefined;
    const lang: 'hi' | 'en' = body.lang === 'en' ? 'en' : 'hi';
    const text = (typeof body.text === 'string' && body.text.trim()) ? body.text.trim() : (lang === 'hi' ? SAMPLE_HI : SAMPLE_EN);

    const config = await getTtsConfig();
    // For test, allow overriding keys from body (not masked) so user can test before saving
    if (body.keys && typeof body.keys === 'object') {
      for (const [k, v] of Object.entries(body.keys)) {
        if (typeof v === 'string' && v && !v.includes('…')) {
          (config.keys as any)[k] = v;
        }
      }
    }

    const result = await synthesize(text, { provider, voice, lang, config });

    const mime = result.format === 'wav' ? 'audio/wav' : 'audio/mpeg';
    return new Response(new Uint8Array(result.audio), {
      headers: {
        'Content-Type': mime,
        'Content-Length': String(result.audio.length),
        'X-Audio-Duration': String(result.duration),
        'X-Audio-Format': result.format,
      },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
