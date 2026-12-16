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
import { writeFile, readFile, unlink, mkdir, rm } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';
import { denoisePcm } from '@/lib/rnnoise';
import { getFileBuffer } from '@/lib/minio';
import { globalStarts } from '@/lib/video/audioTimeline';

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

/**
 * Build ONE master audio for the whole chapter — every scene's voice clip is
 * cleaned (RNNoise + enhance + dead-air cut) then mixed at its exact video
 * offset (the same timeline ffmpegRender uses, incl. transition overlaps).
 * Output = single WAV the render can mux straight onto a silent video — no
 * per-scene audio filters during the (slow) video encode.
 *
 * @param scenes scene docs sorted by order (must contain audio.objectKey,
 *               duration, transition) — pass the SAME set the render filters to
 */
export async function buildMasterAudio(
  scenes: any[],
  onProgress?: (done: number, total: number) => void
): Promise<{ audio: Buffer; duration: number }> {
  const withAudio = scenes.filter((s) => s.audio?.objectKey);
  const workDir = join(tmpdir(), `master-${randomUUID()}`);
  await mkdir(workDir, { recursive: true });
  try {
    // Clean every clip once — consistent loudness/tone across the whole chapter
    const clips: { path: string; idx: number }[] = [];
    for (let i = 0; i < withAudio.length; i++) {
      const s = withAudio[i];
      const ext = s.audio.objectKey.split('.').pop() || 'wav';
      const inPath = join(workDir, `in-${i}.${ext}`);
      const outPath = join(workDir, `clip-${i}.wav`);
      await writeFile(inPath, await getFileBuffer(s.audio.objectKey));
      const { audio } = await cleanAudioBuffer(await readFile(inPath), ext);
      await writeFile(outPath, audio);
      clips.push({ path: outPath, idx: i });
      onProgress?.(i + 1, withAudio.length);
    }

    // Same offsets as the video: scene duration + intra-chunk transition overlap
    const durSecs = withAudio.map((s) => Math.max(0.5, s.duration || 5));
    const transitions = withAudio.map((s) => s.transition || 'none');
    const { starts, totalSec } = globalStarts(durSecs, transitions);

    const args: string[] = ['-y'];
    for (const c of clips) args.push('-i', c.path);
    const filters = clips.map((c, k) => {
      const delayMs = Math.round(starts[c.idx] * 1000);
      return `[${k}:a]aresample=48000,adelay=${delayMs}|${delayMs},apad[a${k}]`;
    });
    filters.push(
      clips.length === 1
        ? `[a0]atrim=0:${totalSec.toFixed(3)}[aout]`
        : `${clips.map((_, k) => `[a${k}]`).join('')}amix=inputs=${clips.length}:duration=first:normalize=0,atrim=0:${totalSec.toFixed(3)}[aout]`
    );
    const tmpOut = join(workDir, 'master.wav');
    args.push('-filter_complex', filters.join(';\n'), '-map', '[aout]', '-acodec', 'pcm_s16le', '-ar', '48000', '-ac', '2', tmpOut);
    await run(args);

    return { audio: await readFile(tmpOut), duration: totalSec };
  } finally {
    rm(workDir, { recursive: true, force: true }).catch(() => {});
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
