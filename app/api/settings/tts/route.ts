import { NextRequest, NextResponse } from 'next/server';
import { getTtsConfig, setTtsConfig, type TtsProvider } from '@/lib/tts';

export const dynamic = 'force-dynamic';

const PROVIDERS: TtsProvider[] = ['kokoro', 'gemini', 'elevenlabs', 'azure', 'openai', 'playht', 'edge'];

/** GET /api/settings/tts — current TTS config (keys are masked). */
export async function GET() {
  try {
    const cfg = await getTtsConfig();
    // Mask API keys for the client
    const masked = { ...cfg.keys };
    for (const k of Object.keys(masked) as (keyof typeof masked)[]) {
      const v = masked[k];
      if (v && typeof v === 'string' && v.length > 8) {
        masked[k] = v.slice(0, 4) + '…' + v.slice(-4);
      }
    }
    return NextResponse.json({ success: true, data: { ...cfg, keys: masked } });
  } catch (e: any) {
    return NextResponse.json({ success: false, error: e.message }, { status: 500 });
  }
}

/** POST /api/settings/tts — update TTS config.
 *  Body: { provider?, keys?: { ... }, voices?: { ... } }
 */
export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const update: Partial<{ provider: TtsProvider; keys: Record<string, string>; voices: Record<string, string> }> = {};

    if (body.provider && PROVIDERS.includes(body.provider)) {
      update.provider = body.provider;
    }
    if (body.keys && typeof body.keys === 'object') {
      // Only accept real new values — skip masked strings (contain "…")
      const clean: Record<string, string> = {};
      for (const [k, v] of Object.entries(body.keys)) {
        if (typeof v === 'string' && !v.includes('…')) clean[k] = v;
      }
      if (Object.keys(clean).length) update.keys = clean;
    }
    if (body.voices && typeof body.voices === 'object') {
      update.voices = body.voices;
    }

    const cfg = await setTtsConfig(update);
    // Return masked
    const masked = { ...cfg.keys };
    for (const k of Object.keys(masked) as (keyof typeof masked)[]) {
      const v = masked[k];
      if (v && typeof v === 'string' && v.length > 8) {
        masked[k] = v.slice(0, 4) + '…' + v.slice(-4);
      }
    }
    return NextResponse.json({ success: true, data: { ...cfg, keys: masked } });
  } catch (e: any) {
    return NextResponse.json({ success: false, error: e.message }, { status: 500 });
  }
}
