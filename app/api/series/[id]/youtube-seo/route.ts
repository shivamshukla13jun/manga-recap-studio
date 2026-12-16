import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Series } from '@/models/Series';
import { generateSeriesSeo } from '@/lib/seriesSeo';
import { fileUrl } from '@/lib/minio';

export const dynamic = 'force-dynamic';

const withUrl = (seo: any) =>
  seo ? { ...seo, thumbnail: seo.thumbnail ? { ...seo.thumbnail, url: fileUrl(seo.thumbnail.objectKey) } : undefined } : null;

/** GET — the series' reusable YouTube SEO pack (or null if not generated yet). */
export async function GET(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    await connectDB();
    const series = await Series.findById(id).select('youtubeSeo').lean() as any;
    if (!series) return NextResponse.json({ success: false, error: 'Series not found' }, { status: 404 });
    return NextResponse.json({ success: true, data: { seo: withUrl(series.youtubeSeo) } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/**
 * POST — generate the SEO pack ONCE (viral title template + copyright-safe
 * description + tags + Nano-Banana thumbnail). If one already exists it is
 * returned as-is unless body {regenerate:true} — so every chapter reuses it.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const { regenerate } = await req.json().catch(() => ({}));
    await connectDB();
    const existing = await Series.findById(id).select('youtubeSeo').lean() as any;
    if (!existing) return NextResponse.json({ success: false, error: 'Series not found' }, { status: 404 });
    if (existing.youtubeSeo && !regenerate) {
      return NextResponse.json({ success: true, data: { seo: withUrl(existing.youtubeSeo), already: true } });
    }
    const seo = await generateSeriesSeo(id);
    await Series.findByIdAndUpdate(id, { $set: { youtubeSeo: seo } });
    return NextResponse.json({ success: true, data: { seo: withUrl(seo) } });
  } catch (error: any) {
    console.error('Series SEO error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** PUT — edit the stored pack (title template / description / tags). */
export async function PUT(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const body = await req.json();
    await connectDB();
    const series = await Series.findById(id);
    if (!series) return NextResponse.json({ success: false, error: 'Series not found' }, { status: 404 });
    const cur = (series.youtubeSeo || {}) as any;
    const seo = {
      ...cur,
      titleTemplate: body.titleTemplate !== undefined ? String(body.titleTemplate).slice(0, 100) : cur.titleTemplate,
      description: body.description !== undefined ? String(body.description).slice(0, 5000) : cur.description,
      tags: Array.isArray(body.tags) ? body.tags.map(String).slice(0, 40) : cur.tags,
    };
    series.youtubeSeo = seo;
    await series.save();
    return NextResponse.json({ success: true, data: { seo: withUrl(seo) } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
