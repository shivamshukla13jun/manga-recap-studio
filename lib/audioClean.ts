/**
 * Audio cleanup — every scene's voice clip goes through the same pipeline so
 * mixed sources (TTS output, mic recordings) sound consistent in the video:
 *
 *   ffmpeg decode → 48kHz mono PCM (rumble cut + resample)
 *   RNNoise (WASM neural denoiser — lib/rnnoise.ts) → noise, hiss, fan, breaths
 *   VAD gate + pause compaction → dead air/breath gaps CUT to ≤200ms
 *   ffmpeg encode → vocal enhance (comp/EQ/limiter) + loudnorm + silence trim
 *
 * Used by the segment render (lib/video/ffmpegRender.ts) and by the
 * /audio-cleanup endpoint which rewrites stored scene audio in place.
 * The browser exporter does the same steps with Web Audio (exportVideo.ts).
 */
import { spawn } from 'child_process';
import { writeFile, readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';
import { denoisePcm } from '@/lib/rnnoise';

/**
 * Preview cache — /audio-preview stores its result here keyed by sceneId so
 * /audio-save can persist the exact clip the user approved, without re-running
 * the whole pipeline. In-memory is fine: the dev server holds both endpoints.
 */
export const previewCache = new Map<string, { audio: Buffer; duration: number }>();

const run = (args: string[]) =>
  new Promise<void>((resolve, reject) => {
    const proc = spawn('ffmpeg', args);
    let stderr = '';
    proc.stderr?.on('data', (d: Buffer) => { stderr += d.toString(); });
    proc.on('error', reject);
    proc.on('close', (code) =>
      code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}: ${stderr.slice(-300)}`))
    );
  });

/** Run the cleanup chain on an audio buffer. Returns a WAV buffer + duration. */
export async function cleanAudioBuffer(
  input: Buffer,
  inExt = 'wav'
): Promise<{ audio: Buffer; duration: number }> {
  const tmpIn = join(tmpdir(), `aclean-in-${randomUUID()}.${inExt}`);
  const tmpRaw = join(tmpdir(), `aclean-raw-${randomUUID()}.f32`);
  const tmpClean = join(tmpdir(), `aclean-clean-${randomUUID()}.f32`);
  const tmpOut = join(tmpdir(), `aclean-out-${randomUUID()}.wav`);
  await writeFile(tmpIn, input);
  try {
    // 1. Decode → mono 48kHz float32 PCM, cut rumble below 80Hz
    await run([
      '-y', '-i', tmpIn,
      '-af', 'aresample=48000,highpass=f=80',
      '-f', 'f32le', '-acodec', 'pcm_f32le', '-ac', '1', tmpRaw,
    ]);
    const raw = await readFile(tmpRaw);
    const pcm = new Float32Array(
      raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength)
    );

    // 2. RNNoise + VAD gate — the real denoise (noise, hiss, breaths)
    const cleaned = await denoisePcm(pcm);
    await writeFile(tmpClean, Buffer.from(cleaned.buffer, cleaned.byteOffset, cleaned.byteLength));

    // 3. Audacity-style vocal enhance: compressor (leveling) → EQ (mud cut at
    // 150Hz, presence boost at 3kHz, air at 9kHz) → limiter → loudnorm → trim
    await run([
      '-y', '-f', 'f32le', '-ar', '48000', '-ac', '1', '-i', tmpClean,
      '-af',
      'acompressor=threshold=-18dB:ratio=4:attack=8:release=180:makeup=3dB,' +
        'equalizer=f=150:t=q:w=1.2:g=-2,equalizer=f=3000:t=q:w=2:g=2.5,equalizer=f=9000:t=h:w=0.7:g=1.5,' +
        'alimiter=limit=0.94:level=false,' +
        'loudnorm=I=-16:TP=-1.5:LRA=11,silenceremove=start_periods=1:start_threshold=-48dB',
      '-acodec', 'pcm_s16le', '-ar', '48000', '-ac', '2', tmpOut,
    ]);
    const audio = await readFile(tmpOut);
    const duration = await ffprobeDuration(tmpOut);
    return { audio, duration };
  } finally {
    for (const p of [tmpIn, tmpRaw, tmpClean, tmpOut]) unlink(p).catch(() => {});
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
