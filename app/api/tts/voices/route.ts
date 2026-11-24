import { NextResponse } from 'next/server';
import { kokoroReachable, listKokoroVoices, kokoroVoiceLabel } from '@/lib/kokoro';

export const dynamic = 'force-dynamic';

// GET /api/tts/voices — Kokoro availability + voice list for the studio picker
export async function GET() {
  const available = await kokoroReachable();
  const voices = available ? await listKokoroVoices() : [];
  return NextResponse.json({
    success: true,
    data: {
      available,
      voices: voices.map((id) => ({ id, label: kokoroVoiceLabel(id) })),
    },
  });
}
