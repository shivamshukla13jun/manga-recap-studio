import { NextResponse } from 'next/server';
import { canTranslate } from '@/lib/translate';

export const dynamic = 'force-dynamic';

// GET /api/ocr-providers — no OCR engine anymore; reports whether AI translation is usable
export async function GET() {
  return NextResponse.json({ success: true, data: [], canTranslate: await canTranslate() });
}
