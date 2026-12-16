import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Chapter } from '@/models/Chapter';
import { uploadFile, deleteFile, fileUrl } from '@/lib/minio';

export const dynamic = 'force-dynamic';
export const maxDuration = 300;

/**
 * POST /api/chapters/[id]/render/upload
 * Saves the browser-rendered MP4 (canvas export) as the chapter's renderVideo
 * — the export already contains all FX/audio mixed, so it IS the final video.
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id: chapterId } = await params;
    const formData = await req.formData();
    const file = formData.get('video') as File | null;
    const aspect = (formData.get('aspect') as string) === '16:9' ? '16:9' : '9:16';
    if (!file) return NextResponse.json({ success: false, error: 'video file required' }, { status: 400 });

    await connectDB();
    const chapter = await Chapter.findById(chapterId);
    if (!chapter) return NextResponse.json({ success: false, error: 'Chapter not found' }, { status: 404 });

    const objectKey = `chapters/${chapterId}/render_${aspect.replace(':', 'x')}.mp4`;
    if (chapter.renderVideo?.objectKey && chapter.renderVideo.objectKey !== objectKey) {
      await deleteFile(chapter.renderVideo.objectKey).catch(() => {});
    }
    const buf = Buffer.from(await file.arrayBuffer());
    const stored = await uploadFile(buf, objectKey, `render_${aspect.replace(':', 'x')}.mp4`, 'video/mp4');

    chapter.renderVideo = {
      url: fileUrl(stored.objectKey),
      objectKey: stored.objectKey,
      fileName: `render_${aspect.replace(':', 'x')}.mp4`,
      fileSize: stored.fileSize,
      format: 'mp4',
      mimeType: 'video/mp4',
    } as any;
    chapter.renderStatus = 'done';
    chapter.renderProgress = 100;
    await chapter.save();

    return NextResponse.json({ success: true, data: { renderVideo: chapter.renderVideo } });
  } catch (error: any) {
    console.error('Render upload error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
