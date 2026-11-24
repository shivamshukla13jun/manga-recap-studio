import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { parseUpload } from '@/lib/upload';
import { uploadFile, deleteFile } from '@/lib/minio';

export const dynamic = 'force-dynamic';

// POST /api/chapters/[id]/document — store the chapter's source PDF in MinIO.
// Kept on chapter.originalCbz so whole-chapter AI story generation
// (POST …/generate-stories) can feed it to Gemini.
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    await connectDB();

    const chapter = await Chapter.findById(id);
    if (!chapter) {
      return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });
    }

    const { file } = await parseUpload(req, 'document');
    if (!file) {
      return NextResponse.json({ success: false, error: 'No document uploaded (field "document")' }, { status: 400 });
    }
    const isPdf = /\.pdf$/i.test(file.originalname) || file.mimetype === 'application/pdf';
    if (!isPdf) {
      return NextResponse.json({ success: false, error: 'Only PDF documents are supported' }, { status: 400 });
    }

    const stored = await uploadFile(
      file.buffer,
      `chapters/${id}/document-${Date.now()}.pdf`,
      file.originalname,
      'application/pdf'
    );

    // Replace any previously stored source document
    const oldKey = chapter.originalCbz?.objectKey;
    if (oldKey && oldKey !== stored.objectKey) await deleteFile(oldKey);

    chapter.originalCbz = stored as any;
    await chapter.save();

    return NextResponse.json({ success: true, data: chapter });
  } catch (error: any) {
    console.error('Chapter document upload error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
