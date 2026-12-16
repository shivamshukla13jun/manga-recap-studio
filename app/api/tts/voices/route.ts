import { NextRequest, NextResponse } from 'next/server';
import { kokoroReachable } from '@/lib/kokoro';
import { getTtsConfig, listVoices, providerReady, TTS_PROVIDERS, type TtsProvider } from '@/lib/tts';

export const dynamic = 'force-dynamic';

// GET /api/tts/voices?provider=... — voice list for the active (or specified) provider
export async function GET(req: NextRequest) {
  try {
    const cfg = await getTtsConfig();
    const qp = req.nextUrl.searchParams.get('provider') as TtsProvider | null;
    const provider = qp && TTS_PROVIDERS.some((p) => p.id === qp) ? qp : cfg.provider;

    const available = await providerReady(provider, cfg);
    const voices = await listVoices(provider, cfg);

    return NextResponse.json({
      success: true,
      data: {
        provider,
        available,
        voices,
        selectedVoice: cfg.voices[provider] || '',
        // Legacy compat — studio voice picker expects this shape
        ...(provider === 'kokoro' ? { kokoroAvailable: await kokoroReachable() } : {}),
      },
    });
  } catch (e: any) {
    return NextResponse.json({ success: false, error: e.message }, { status: 500 });
  }
}
