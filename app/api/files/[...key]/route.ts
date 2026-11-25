import { NextRequest, NextResponse } from 'next/server';
import { getFileStream, getFileBuffer, statFile, mimeFor, MINIO_BUCKET } from '@/lib/minio';
import { fixWavHeader } from '@/lib/kokoro';

export const dynamic = 'force-dynamic';

/**
 * GET /api/files/<objectKey> — streams a file out of MinIO through Node.
 * Everything the browser needs (page images, covers, audio) is served
 * same-origin through this route, so canvases stay untainted.
 */
export async function GET(req: NextRequest, { params }: { params: Promise<{ key: string[] }> }) {
  try {
    const { key } = await params;
    const objectKey = key.map(decodeURIComponent).join('/');
    if (!objectKey || objectKey.includes('..')) {
      return NextResponse.json({ success: false, error: 'Invalid key' }, { status: 400 });
    }

    const stat = await statFile(objectKey);
    const contentType = (stat.metaData?.['content-type'] as string) || mimeFor(objectKey);

    // Audio: serve from memory with a repaired WAV header and byte-range support,
    // so <audio> can seek/scrub (Kokoro WAVs carry placeholder sizes).
    if (/^audio\//.test(contentType) || /\.(wav|mp3|m4a|ogg)$/i.test(objectKey)) {
      let buf = await getFileBuffer(objectKey);
      if (/\.wav$/i.test(objectKey) || /wav/.test(contentType)) buf = fixWavHeader(buf);
      const total = buf.length;
      const headers: Record<string, string> = {
        'Content-Type': contentType,
        'Accept-Ranges': 'bytes',
        'Cache-Control': 'no-cache',
      };
      const m = /^bytes=(\d*)-(\d*)$/.exec(req.headers.get('range') || '');
      if (m && (m[1] || m[2])) {
        let start = m[1] ? parseInt(m[1], 10) : Math.max(0, total - parseInt(m[2], 10));
        let end = m[1] && m[2] ? parseInt(m[2], 10) : total - 1;
        end = Math.min(end, total - 1);
        if (start > end || start >= total) {
          return new NextResponse(null, { status: 416, headers: { 'Content-Range': `bytes */${total}` } });
        }
        const part = buf.subarray(start, end + 1);
        return new NextResponse(part as any, {
          status: 206,
          headers: { ...headers, 'Content-Range': `bytes ${start}-${end}/${total}`, 'Content-Length': String(part.length) },
        });
      }
      return new NextResponse(buf as any, { status: 200, headers: { ...headers, 'Content-Length': String(total) } });
    }

    const stream = await getFileStream(objectKey);

    const webStream = new ReadableStream({
      start(controller) {
        stream.on('data', (chunk) => controller.enqueue(chunk));
        stream.on('end', () => controller.close());
        stream.on('error', (err) => controller.error(err));
      },
      cancel() {
        stream.destroy();
      },
    });

    return new NextResponse(webStream as any, {
      status: 200,
      headers: {
        'Content-Type': contentType,
        'Content-Length': String(stat.size),
        'Cache-Control': 'public, max-age=31536000, immutable',
        'X-Content-Bucket': MINIO_BUCKET,
      },
    });
  } catch (error: any) {
    if (error?.code === 'NoSuchKey' || error?.code === 'NotFound') {
      return NextResponse.json({ success: false, error: 'File not found' }, { status: 404 });
    }
    console.error('MinIO file serve error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
