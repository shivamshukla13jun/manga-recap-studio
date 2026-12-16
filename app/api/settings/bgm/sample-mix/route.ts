import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Setting } from '@/models/Setting';
import { Scene } from '@/models/Scene';
import { getFileBuffer } from '@/lib/minio';
import { ensurePresetFile } from '@/lib/bgm';
import { spawn } from 'child_process';
import { writeFile, readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';

export const dynamic = 'force-dynamic';

/**
 * GET /api/settings/bgm/sample-mix?presetId=&volume=
 * Mixes a REAL scene's narration with a music track (preset or the saved one)
 * so you can hear the combo before using it everywhere. Returns MP3 audio.
 */
export async function GET(req: NextRequest) {
  const id = randomUUID();
  const tmpNarr = join(tmpdir(), `smix-n-${id}.wav`);
  const tmpMus = join(tmpdir(), `smix-m-${id}.wav`);
  const tmpOut = join(tmpdir(), `smix-o-${id}.mp3`);
  try {
    const url = new URL(req.url);
    const presetId = url.searchParams.get('presetId') || '';
    const volume = Math.min(1, Math.max(0, parseFloat(url.searchParams.get('volume') || '0.15') || 0.15));

    await connectDB();

    // Latest scene that has narration audio — real voice, real noise.
    const scene = await Scene.findOne({ 'audio.objectKey': { $exists: true, $ne: '' } }).sort({ _id: -1 }).lean() as any;
    if (!scene?.audio?.objectKey) {
      return NextResponse.json({ success: false, error: 'No scene audio found — generate voice first' }, { status: 404 });
    }

    let musBuf: Buffer;
    if (presetId) {
      musBuf = (await ensurePresetFile(presetId)).buffer;
    } else {
      const doc = await Setting.findOne({ name: 'bgm' }).lean() as any;
      if (!doc?.value?.objectKey) {
        return NextResponse.json({ success: false, error: 'No music selected — pick a preset or upload a track' }, { status: 400 });
      }
      musBuf = await getFileBuffer(doc.value.objectKey);
    }
    const narrBuf = await getFileBuffer(scene.audio.objectKey);

    await writeFile(tmpNarr, narrBuf);
    await writeFile(tmpMus, musBuf);

    const dur = Math.min(30, Math.max(5, scene.audio.duration || 15));
    await new Promise<void>((resolve, reject) => {
      const proc = spawn('ffmpeg', [
        '-hide_banner', '-y', '-i', tmpNarr, '-stream_loop', '-1', '-i', tmpMus,
        '-filter_complex',
        `[1:a]volume=${volume},atrim=duration=${dur},afade=t=in:d=1,afade=t=out:st=${dur - 3}:d=3[bg];` +
        `[0:a]atrim=duration=${dur}[v];[v][bg]amix=inputs=2:duration=first:normalize=0[aout]`,
        '-map', '[aout]', '-ac', '2', '-b:a', '160k', tmpOut,
      ]);
      let err = '';
      proc.stderr?.on('data', (d: Buffer) => { err += d.toString(); });
      proc.on('close', (c) => (c === 0 ? resolve() : reject(new Error(`ffmpeg ${c}: ${err.slice(-300)}`))));
      proc.on('error', reject);
    });

    const mp3 = await readFile(tmpOut);
    return new NextResponse(new Uint8Array(mp3), {
      headers: { 'Content-Type': 'audio/mpeg', 'Cache-Control': 'no-store' },
    });
  } catch (error: any) {
    console.error('BGM sample-mix error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  } finally {
    unlink(tmpNarr).catch(() => {});
    unlink(tmpMus).catch(() => {});
    unlink(tmpOut).catch(() => {});
  }
}
