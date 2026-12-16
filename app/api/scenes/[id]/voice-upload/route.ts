import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { uploadFile, deleteFile } from '@/lib/minio';
import { spawn } from 'child_process';
import { writeFile, readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';

export const dynamic = 'force-dynamic';

/**
 * POST /api/scenes/[id]/voice-upload
 * Upload a recorded voice clip for a single scene. Converts webm/opus to WAV.
 *
 * Body: FormData { audio: File }
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const tmpIn = join(tmpdir(), `voice-in-${randomUUID()}.webm`);
  const tmpOut = join(tmpdir(), `voice-out-${randomUUID()}.wav`);
  try {
    const { id: sceneId } = await params;
    const formData = await req.formData();
    const audioFile = formData.get('audio') as File | null;
    if (!audioFile) {
      return NextResponse.json({ success: false, error: 'audio file required' }, { status: 400 });
    }

    await connectDB();
    const scene = await Scene.findById(sceneId);
    if (!scene) {
      return NextResponse.json({ success: false, error: 'Scene not found' }, { status: 404 });
    }

    // Write temp file
    await writeFile(tmpIn, Buffer.from(await audioFile.arrayBuffer()));

    // Convert webm → WAV 24kHz mono
    await new Promise<void>((resolve, reject) => {
      const proc = spawn('ffmpeg', [
        '-y', '-i', tmpIn,
        '-acodec', 'pcm_s16le', '-ar', '24000', '-ac', '1',
        tmpOut,
      ]);
      proc.on('close', (code) => code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}`)));
      proc.on('error', reject);
    });

    const wavBuf = await readFile(tmpOut);
    const duration = await ffprobeDuration(tmpOut);

    // Upload to MinIO
    const stored = await uploadFile(
      wavBuf,
      `chapters/${scene.chapterId}/audio/${sceneId}-voice-${Date.now()}.wav`,
      `voice-${sceneId}.wav`,
      'audio/wav'
    );

    // Clean up old audio
    if (scene.audio?.objectKey) await deleteFile(scene.audio.objectKey).catch(() => {});

    scene.audio = {
      url: stored.url,
      objectKey: stored.objectKey,
      duration,
      format: 'wav',
      fileSize: stored.fileSize,
    } as any;
    if (duration > 0) scene.duration = Math.ceil((duration + 0.3) * 2) / 2;
    await scene.save();

    return NextResponse.json({
      success: true,
      data: { audio: scene.audio, duration: scene.duration },
    });
  } catch (error: any) {
    console.error('Voice upload error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  } finally {
    unlink(tmpIn).catch(() => {});
    unlink(tmpOut).catch(() => {});
  }
}

function ffprobeDuration(filePath: string): Promise<number> {
  return new Promise((resolve) => {
    const proc = spawn('ffprobe', [
      '-i', filePath, '-show_entries', 'format=duration',
      '-v', 'quiet', '-of', 'csv=p=0',
    ]);
    let out = '';
    proc.stdout?.on('data', (d: Buffer) => { out += d.toString(); });
    proc.on('close', () => resolve(parseFloat(out.trim()) || 0));
    proc.on('error', () => resolve(0));
  });
}
