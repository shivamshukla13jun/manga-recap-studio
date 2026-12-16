import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { uploadFile, deleteFile } from '@/lib/minio';
import { spawn } from 'child_process';
import { writeFile, readFile, mkdir, rm } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';

export const dynamic = 'force-dynamic';

/**
 * POST /api/chapters/[id]/teleprompter-audio
 * Receives a continuous voice recording + scene boundary timestamps.
 * Splits the audio at each timestamp via ffmpeg and saves each segment
 * as the corresponding scene's audio in MinIO.
 *
 * Body (FormData):
 *   audio: File (webm/opus recording from teleprompter)
 *   timestamps: JSON string — [{ sceneIdx: number, time: number (ms) }, ...]
 *   sceneIds: JSON string — string[] (scene _ids in order)
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const workDir = join(tmpdir(), `tp-audio-${randomUUID()}`);
  try {
    const { id: chapterId } = await params;
    const formData = await req.formData();
    const audioFile = formData.get('audio') as File | null;
    const timestampsRaw = formData.get('timestamps') as string | null;
    const sceneIdsRaw = formData.get('sceneIds') as string | null;
    const totalMsRaw = formData.get('totalMs') as string | null;

    if (!audioFile || !timestampsRaw || !sceneIdsRaw) {
      return NextResponse.json({ success: false, error: 'audio, timestamps, and sceneIds are required' }, { status: 400 });
    }

    const timestamps: { sceneIdx: number; time: number }[] = JSON.parse(timestampsRaw);
    const sceneIds: string[] = JSON.parse(sceneIdsRaw);

    await connectDB();
    const scenes = await Scene.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 });
    if (!scenes.length) {
      return NextResponse.json({ success: false, error: 'No scenes found' }, { status: 404 });
    }

    // Save the recording to a temp file
    await mkdir(workDir, { recursive: true });
    const audioBuf = Buffer.from(await audioFile.arrayBuffer());
    const inputPath = join(workDir, 'recording.webm');
    await writeFile(inputPath, audioBuf);

    // Use client-supplied totalMs (MediaRecorder knows the elapsed time);
    // fall back to ffprobe, which may return 0 for live-recorded webm.
    const totalDurationMs =
      (totalMsRaw ? parseFloat(totalMsRaw) : 0) ||
      (await ffprobeDuration(inputPath) * 1000);
    if (totalDurationMs <= 0) {
      return NextResponse.json({ success: false, error: 'Could not determine audio duration' }, { status: 500 });
    }

    // Build per-scene time ranges from timestamps.
    // timestamps[i].time = when the user moved to scene timestamps[i].sceneIdx.
    // Each scene's audio runs from its start time to the next scene's start time
    // (or end of recording for the last scene).
    const sorted = [...timestamps].sort((a, b) => a.time - b.time);
    const segments: { sceneId: string; startMs: number; endMs: number }[] = [];

    for (let i = 0; i < sorted.length; i++) {
      const { sceneIdx, time } = sorted[i];
      const sceneId = sceneIds[sceneIdx];
      if (!sceneId) continue;
      const endMs = i < sorted.length - 1 ? sorted[i + 1].time : totalDurationMs;
      if (endMs - time < 200) continue; // skip near-empty segments
      segments.push({ sceneId, startMs: time, endMs });
    }

    if (!segments.length) {
      return NextResponse.json({ success: false, error: 'No usable audio segments' }, { status: 400 });
    }

    // Split each segment with ffmpeg and upload
    let saved = 0;
    for (const seg of segments) {
      const scene = scenes.find((s) => s._id.toString() === seg.sceneId);
      if (!scene) continue;

      const segPath = join(workDir, `seg-${seg.sceneId}.wav`);
      const startSec = (seg.startMs / 1000).toFixed(3);
      const durSec = ((seg.endMs - seg.startMs) / 1000).toFixed(3);

      await ffmpegSplit(inputPath, segPath, startSec, durSec);

      let segBuf: Buffer;
      try {
        segBuf = await readFile(segPath);
      } catch {
        console.warn(`[teleprompter-audio] segment for scene ${seg.sceneId} failed`);
        continue;
      }

      const segDuration = await ffprobeDuration(segPath);
      if (segDuration <= 0) continue;

      const stored = await uploadFile(
        segBuf,
        `chapters/${chapterId}/audio/${seg.sceneId}-voice-${Date.now()}.wav`,
        `voice-${seg.sceneId}.wav`,
        'audio/wav'
      );

      // Clean up old audio
      if (scene.audio?.objectKey) await deleteFile(scene.audio.objectKey).catch(() => {});

      scene.audio = {
        url: stored.url,
        objectKey: stored.objectKey,
        duration: segDuration,
        format: 'wav',
        fileSize: stored.fileSize,
      } as any;
      // Update scene duration to match the voice
      if (segDuration > 0) scene.duration = Math.ceil((segDuration + 0.3) * 2) / 2;
      await scene.save();
      saved++;
    }

    return NextResponse.json({
      success: true,
      data: {
        saved,
        total: segments.length,
        totalDuration: Math.round(totalDurationMs / 100) / 10,
      },
    });
  } catch (error: any) {
    console.error('Teleprompter audio split error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  } finally {
    rm(workDir, { recursive: true, force: true }).catch(() => {});
  }
}

/* ---- helpers ---- */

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

function ffmpegSplit(input: string, output: string, startSec: string, durSec: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const proc = spawn('ffmpeg', [
      '-y', '-ss', startSec, '-t', durSec,
      '-i', input,
      // Re-encode to WAV (webm/opus → pcm) for clean splitting
      '-acodec', 'pcm_s16le', '-ar', '24000', '-ac', '1',
      output,
    ]);
    proc.on('close', (code) => code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}`)));
    proc.on('error', reject);
  });
}
