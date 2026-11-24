import { NextRequest, NextResponse } from 'next/server';
import { translateText } from '@/lib/translate';

export const dynamic = 'force-dynamic';

// POST /api/translate { text, target: 'hi' | 'en' } — AI translation (Gemini/Ollama)
export async function POST(req: NextRequest) {
  try {
    const { text, target } = await req.json();
    const translated = await translateText(String(text || ''), target === 'en' ? 'en' : 'hi');
    return NextResponse.json({ success: true, data: { text: translated } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
