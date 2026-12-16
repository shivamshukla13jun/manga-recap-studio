import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Series } from '@/models/Series';
import { parseUpload } from '@/lib/upload';
import { uploadFile, fileUrl } from '@/lib/minio';
import { extname } from 'path';

export const dynamic = 'force-dynamic';

// POST /api/series/[id]/cover — replace the series cover (multipart 'cover'
// image file). Also refreshes bannerImage to match, like creation does.
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const { file } = await parseUpload(req, 'cover');
    if (!file || file.buffer.length === 0) {
      return NextResponse.json({ success: false, error: 'No cover image provided' }, { status: 400 });
    }

    await connectDB();
    const series = await Series.findById(id);
    if (!series) return NextResponse.json({ success: false, error: 'Series not found' }, { status: 404 });

    const ext = extname(file.originalname || '') || '.jpg';
    // Bust caches (browser + /api/files streaming) with a new object key each update.
    const key = `series/${id}/cover-${Date.now()}${ext}`;
    const stored = await uploadFile(file.buffer, key, file.originalname || 'cover', file.mimetype || 'image/jpeg');

    series.coverImage = stored.url || fileUrl(key);
    series.bannerImage = series.coverImage;
    await series.save();

    return NextResponse.json({ success: true, data: { coverImage: series.coverImage, bannerImage: series.bannerImage } });
  } catch (error: any) {
    console.error('Cover update failed:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
