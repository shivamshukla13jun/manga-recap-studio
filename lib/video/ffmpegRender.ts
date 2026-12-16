/**
 * Server-side FFmpeg video render — builds an MP4 from chapter scenes using
 * FFmpeg's zoompan filter for camera animation, xfade for transitions, and
 * audio mixing at correct offsets. Stores the result in MinIO.
 *
 * This runs in the background — the API route fires it and polls progress.
 */
import { spawn } from 'child_process';
import { writeFile, readFile, mkdir, rm, rename } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';
import sharp from 'sharp';
import { getFileBuffer, uploadFile, fileUrl } from '@/lib/minio';
import { keptSegments, keptFraction, normalizeCropX } from '@/lib/video/cleanup';
import { FPS, FRAME_SIZE, type Aspect, clampKeyframe, visibleHalf } from '@/lib/video/camera';
import { sceneCamera, effectiveImageHeight } from '@/lib/video/project';
import { cleanAudioBuffer } from '@/lib/audioClean';
import { globalStarts, TRANS_DUR, CHUNK } from '@/lib/video/audioTimeline';

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

function keyFromUrl(url?: string): string {
  const m = (url || '').match(/\/api\/files\/(.+?)(?:\?|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

/** Build the cleaned (cuts + left/right crop applied) scene image at full resolution. */
async function buildCleanedImage(
  imageBuffer: Buffer,
  cuts?: { top: number; bottom: number }[],
  cropX?: { left: number; right: number }
): Promise<{ buffer: Buffer; width: number; height: number }> {
  const meta = await sharp(imageBuffer).metadata();
  const iw = meta.width || 1;
  const ih = meta.height || 1;

  const cx = normalizeCropX(cropX);
  const x0 = Math.min(iw - 1, Math.round(cx.left * iw));
  const keptW = Math.min(iw - x0, Math.max(1, Math.round(iw * (1 - cx.left - cx.right))));
  const hasCrop = x0 > 0 || keptW < iw;

  const segs = keptSegments(cuts);
  // If no effective cuts or crop, return as-is
  if (!hasCrop && segs.length === 1 && segs[0].start <= 0.001 && segs[0].end >= 0.999) {
    return { buffer: imageBuffer, width: iw, height: ih };
  }

  const parts: { buf: Buffer; h: number }[] = [];
  let totalH = 0;
  for (const seg of segs) {
    const top = Math.max(0, Math.min(ih - 1, Math.round(seg.start * ih)));
    const h = Math.min(ih - top, Math.max(1, Math.round((seg.end - seg.start) * ih)));
    parts.push({
      buf: await sharp(imageBuffer).extract({ left: x0, top, width: keptW, height: h }).png().toBuffer(),
      h,
    });
    totalH += h;
  }
  if (!parts.length) return { buffer: imageBuffer, width: iw, height: ih };
  if (parts.length === 1) return { buffer: parts[0].buf, width: keptW, height: parts[0].h };

  let y = 0;
  const composites = parts.map((p) => {
    const item = { input: p.buf, top: y, left: 0 };
    y += p.h;
    return item;
  });
  const result = await sharp({
    create: { width: keptW, height: totalH, channels: 3, background: '#000000' },
  })
    .composite(composites)
    .jpeg({ quality: 95 })
    .toBuffer();

  return { buffer: result, width: keptW, height: totalH };
}

/* ------------------------------------------------------------------ */
/* FFmpeg zoompan expressions                                          */
/* ------------------------------------------------------------------ */

/**
 * Convert our camera keyframes (cx/cy/zoom in 0-1 image space) to FFmpeg
 * zoompan filter expressions that interpolate linearly between start→end.
 */
function zoompanExpr(
  cam: { start: { cx: number; cy: number; zoom: number }; end: { cx: number; cy: number; zoom: number } },
  iw: number,
  ih: number,
  ow: number,
  oh: number,
  totalFrames: number
) {
  // FFmpeg zoompan zoom: how much the image is scaled.
  // Our zoom=1 → image width fills output width → ffZ = ow/iw
  // Our zoom=2 → 2x closer → ffZ = 2*ow/iw
  const zs = cam.start.zoom * ow / iw;
  const ze = cam.end.zoom * ow / iw;

  // Ensure minimum zoom so the output is always filled
  const minZ = Math.max(ow / iw, oh / ih);
  const clampedZs = Math.max(zs, minZ);
  const clampedZe = Math.max(ze, minZ);

  const d = Math.max(1, totalFrames - 1);

  // Zoom expression
  const zExpr = clampedZs === clampedZe
    ? `${clampedZs.toFixed(6)}`
    : `${clampedZs.toFixed(6)}+(${(clampedZe - clampedZs).toFixed(6)})*on/${d}`;

  // X position: center in zoomed space minus half output
  // x = cx * iw * z - ow/2
  const xs = cam.start.cx * iw;
  const xe = cam.end.cx * iw;
  const xExpr = `max(0,min(iw*zoom-${ow},(${xs.toFixed(2)}+(${(xe - xs).toFixed(2)})*on/${d})*zoom-${ow / 2}))`;

  // Y position
  const ys = cam.start.cy * ih;
  const ye = cam.end.cy * ih;
  const yExpr = `max(0,min(ih*zoom-${oh},(${ys.toFixed(2)}+(${(ye - ys).toFixed(2)})*on/${d})*zoom-${oh / 2}))`;

  return { z: zExpr, x: xExpr, y: yExpr };
}

/** Map our transition names to FFmpeg xfade transition names. */
function ffmpegTransition(t: string): string {
  const map: Record<string, string> = {
    fade: 'fade', dissolve: 'dissolve', slide: 'slideleft',
    wipe: 'wipeleft', 'push-cut': 'slideright', 'blur-slide': 'smoothleft',
    'linear-blur': 'smoothleft', 'cross-zoom': 'circleopen',
    'zoom-in-out': 'circleopen', iris: 'circleopen', flip: 'horzopen',
  };
  return map[t] || 'fade';
}

/* ------------------------------------------------------------------ */
/* Main render function                                                */
/* ------------------------------------------------------------------ */

export interface RenderOptions {
  chapterId: string;
  aspect: Aspect;
  /** Callback: 0-100 percentage */
  onProgress?: (pct: number) => void;
  /** Optional background music — looped under narration at `volume`, faded out at the end. */
  bgm?: { objectKey: string; volume: number };
  /** Pre-built master narration track (one enhanced WAV for the whole chapter).
      When set, scenes render video-only and this is muxed on at the end —
      skips per-scene audio download/clean/mix entirely. */
  masterAudio?: { objectKey: string };
}

export async function renderWithFFmpeg(
  scenes: any[],
  opts: RenderOptions
): Promise<{ objectKey: string; url: string; fileSize: number }> {
  const { aspect, chapterId, onProgress, bgm, masterAudio } = opts;
  const { width: OW, height: OH } = FRAME_SIZE[aspect];
  const workDir = join(tmpdir(), `render-${randomUUID()}`);
  await mkdir(workDir, { recursive: true });

  const validScenes = scenes.filter((s) => s.image && s.imageWidth && s.imageHeight && s.audio?.objectKey);
  if (!validScenes.length) throw new Error('No scenes with images + audio to render');
  const skipped = scenes.length - validScenes.length;
  if (skipped > 0) console.warn(`[render] ${skipped} scene(s) skipped — no audio`);

  try {
    // --- 1. Download and prepare scene images + audio ---
    const sceneFiles: {
      imgPath: string;
      audioPath: string | null;
      durSec: number;
      frames: number;
      cam: { start: { cx: number; cy: number; zoom: number }; end: { cx: number; cy: number; zoom: number } };
      iw: number;
      ih: number;
      transition: string;
    }[] = [];

    onProgress?.(2);

    for (let i = 0; i < validScenes.length; i++) {
      const s = validScenes[i];
      const imgKey = keyFromUrl(s.image);
      if (!imgKey) throw new Error(`Scene ${i + 1}: image not in MinIO`);

      // Download and apply cuts
      const raw = await getFileBuffer(imgKey);
      const { buffer: cleaned, width: cw, height: ch } = await buildCleanedImage(raw, s.cuts, s.cropX);

      const imgPath = join(workDir, `scene_${i}.jpg`);
      await writeFile(imgPath, cleaned);

      // Audio — cleaned up-front (RNNoise denoise + VAD gate + loudnorm) and
      // mixed in the final mux pass; skipped entirely when a master track exists.
      let audioPath: string | null = null;
      const audioKey = s.audio?.objectKey;
      if (audioKey && !masterAudio) {
        try {
          const aBuf = await getFileBuffer(audioKey);
          audioPath = join(workDir, `audio_${i}.wav`);
          try {
            const { audio } = await cleanAudioBuffer(aBuf, s.audio?.format || 'wav');
            await writeFile(audioPath, audio);
          } catch {
            await writeFile(audioPath, aBuf);
          }
        } catch {
          audioPath = null;
        }
      }

      const durSec = Math.max(0.5, s.duration || 5);
      const frames = Math.round(durSec * FPS);
      const cam = sceneCamera(s, aspect);

      sceneFiles.push({
        imgPath,
        audioPath,
        durSec,
        frames,
        cam,
        iw: cw,
        ih: ch,
        transition: s.transition || 'none',
      });

      onProgress?.(2 + Math.round((i / validScenes.length) * 18));
    }

    // --- 2. Render segments ---
    // Windows caps a spawned command line at ~32K chars — the filtergraph for
    // many scenes blows past it (ENAMETOOLONG at spawn, ~20%). ffmpeg lacks a
    // reliable way to load a complex graph from a file on this build, so the
    // video renders in SEGMENTS of ~12 scenes (each segment's args stay a few
    // KB), then concat demuxer joins them with -c copy (fast, no re-encode).
    const rel = (p: string) => p.startsWith(workDir) ? p.slice(workDir.length + 1) : p;

    // Split into chunks, preferring boundaries where the next scene's
    // transition is already 'none' (a transition at a chunk boundary is lost,
    // so cut where it does no harm).
    const chunks: typeof sceneFiles[] = [];
    {
      let start = 0;
      while (start < sceneFiles.length) {
        let end = Math.min(start + CHUNK, sceneFiles.length);
        while (end < sceneFiles.length && end < start + CHUNK + 4 && sceneFiles[end].transition !== 'none') {
          end++;
        }
        chunks.push(sceneFiles.slice(start, end));
        start = end;
      }
    }

    const runFfmpeg = (args: string[], onFrame?: (frame: number) => void) =>
      new Promise<void>((resolve, reject) => {
        const proc = spawn('ffmpeg', args, { cwd: workDir, stdio: ['ignore', 'pipe', 'pipe'] });
        let stderr = '';
        proc.stderr?.on('data', (data: Buffer) => {
          const line = data.toString();
          stderr += line;
          const m = line.match(/frame=\s*(\d+)/);
          if (m && onFrame) onFrame(parseInt(m[1], 10));
        });
        proc.on('close', (code) => {
          if (code === 0) return resolve();
          // Persist the full log for post-mortem debugging — workDir gets deleted
          const logPath = join(tmpdir(), `ffmpeg-render-${chapterId}.log`);
          writeFile(logPath, `ARGS:\n${args.join(' ')}\n\nSTDERR:\n${stderr}`).catch(() => {});
          reject(new Error(`FFmpeg exited with code ${code}: ${stderr.slice(-500).trim()}`));
        });
        proc.on('error', (err) => reject(new Error(`FFmpeg spawn failed: ${err.message}`)));
      });

    const ffprobeDuration = (filePath: string) =>
      new Promise<number>((resolve) => {
        const proc = spawn('ffprobe', ['-i', filePath, '-show_entries', 'format=duration', '-v', 'quiet', '-of', 'csv=p=0']);
        let out = '';
        proc.stdout?.on('data', (d: Buffer) => { out += d.toString(); });
        proc.on('close', () => resolve(parseFloat(out.trim()) || 0));
        proc.on('error', () => resolve(0));
      });

    // Total frames across the whole video (xfade overlaps subtracted)
    let totalFrames = 0;
    for (let i = 0; i < sceneFiles.length; i++) {
      totalFrames += sceneFiles[i].frames;
      if (i > 0 && sceneFiles[i].transition !== 'none') totalFrames -= Math.round(TRANS_DUR * FPS);
    }
    let framesDone = 0;
    onProgress?.(20);

    const segPaths: string[] = [];
    for (let c = 0; c < chunks.length; c++) {
      const chunk = chunks[c];
      const args: string[] = ['-y'];
      for (const sf of chunk) {
        // Single input frame — zoompan d=N emits N output frames per input
        // frame, so -loop would multiply the output ~25× (fps of the loop).
        args.push('-i', rel(sf.imgPath));
      }
      const filters: string[] = [];
      // Zoompan per scene
      for (let j = 0; j < chunk.length; j++) {
        const sf = chunk[j];
        const zp = zoompanExpr(sf.cam, sf.iw, sf.ih, OW, OH, sf.frames);
        filters.push(
          // Image enhancement (pop color/contrast + mild sharpen) baked into the video
          `[${j}:v]zoompan=z='${zp.z}':x='${zp.x}':y='${zp.y}':d=${sf.frames}:s=${OW}x${OH}:fps=${FPS},eq=saturation=1.15:contrast=1.07:brightness=0.02,unsharp=5:5:0.4,format=yuv420p[v${j}]`
        );
      }
      // Chain transitions within the chunk
      if (chunk.length === 1) {
        filters.push(`[v0]null[vout]`);
      } else {
        let prevLabel = 'v0';
        let offsetSec = chunk[0].durSec;
        for (let j = 1; j < chunk.length; j++) {
          const t = chunk[j].transition;
          const outLabel = j === chunk.length - 1 ? 'vout' : `xf${j}`;
          if (t !== 'none') {
            const xfOffset = Math.max(0, offsetSec - TRANS_DUR);
            filters.push(
              `[${prevLabel}][v${j}]xfade=transition=${ffmpegTransition(t)}:duration=${TRANS_DUR}:offset=${xfOffset.toFixed(3)}[${outLabel}]`
            );
            offsetSec = xfOffset + chunk[j].durSec;
          } else {
            filters.push(`[${prevLabel}][v${j}]concat=n=2:v=1:a=0[${outLabel}]`);
            offsetSec += chunk[j].durSec;
          }
          prevLabel = outLabel;
        }
      }
      // Video-only segment — audio (master track or per-scene clips) is muxed
      // in a fast final pass so the encode carries no audio filters.
      args.push('-filter_complex', filters.join(';\n'));
      args.push('-map', '[vout]', '-an');
      args.push('-c:v', 'libx264', '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', String(FPS));
      const segName = `seg_${String(c).padStart(3, '0')}.mp4`;
      args.push(segName);

      const chunkFrames = chunk.reduce((a, s, j) => a + s.frames - (j > 0 && s.transition !== 'none' ? Math.round(TRANS_DUR * FPS) : 0), 0);
      const baseDone = framesDone;
      await runFfmpeg(args, (frame) => {
        const pct = Math.min(95, 20 + Math.round(((baseDone + Math.min(frame, chunkFrames)) / totalFrames) * 75));
        onProgress?.(pct);
      });
      framesDone += chunkFrames;
      segPaths.push(segName);
    }

    // --- 3. Concat segments → final MP4 (stream copy, fast) ---
    const concatPath = join(workDir, 'concat.txt');
    await writeFile(concatPath, segPaths.map((p) => `file '${p}'`).join('\n'), 'utf-8');
    const outputPath = join(workDir, 'output.mp4');
    await runFfmpeg([
      '-y', '-f', 'concat', '-safe', '0', '-i', rel(concatPath),
      '-c', 'copy', '-movflags', '+faststart', 'output.mp4',
    ]);

    // --- 4. Audio mux — voice (master track OR per-scene clips) + bgm under it ---
    // Video is stream-copied; only audio is encoded — this pass is seconds, not minutes.
    {
      const totalSec = await ffprobeDuration(outputPath);
      const mixArgs: string[] = ['-y', '-i', 'output.mp4'];
      const mixFilters: string[] = [];
      let inIdx = 1;

      // Voice source — one master track, or per-scene clips delayed to their offsets
      const voiceLabel = '[voice]';
      if (masterAudio?.objectKey) {
        const mPath = join(workDir, 'master.wav');
        await writeFile(mPath, await getFileBuffer(masterAudio.objectKey));
        mixArgs.push('-i', rel(mPath));
        mixFilters.push(`[${inIdx++}:a]aresample=48000,atrim=0:${totalSec.toFixed(3)}[voice]`);
      } else {
        const { starts } = globalStarts(
          sceneFiles.map((sf) => sf.durSec),
          sceneFiles.map((sf) => sf.transition)
        );
        const clipIdx: number[] = [];
        for (let i = 0; i < sceneFiles.length; i++) {
          if (sceneFiles[i].audioPath) {
            mixArgs.push('-i', rel(sceneFiles[i].audioPath!));
            clipIdx.push(i);
          }
        }
        if (clipIdx.length === 0) {
          mixFilters.push(`anullsrc=r=44100:cl=stereo,atrim=0:${totalSec.toFixed(3)}[voice]`);
        } else {
          clipIdx.forEach((sceneIdx, k) => {
            const delayMs = Math.round(starts[sceneIdx] * 1000);
            mixFilters.push(`[${inIdx + k}:a]aresample=48000,adelay=${delayMs}|${delayMs},apad[a${k}]`);
          });
          inIdx += clipIdx.length;
          mixFilters.push(
            clipIdx.length === 1
              ? `[a0]atrim=0:${totalSec.toFixed(3)}[voice]`
              : `${clipIdx.map((_, k) => `[a${k}]`).join('')}amix=inputs=${clipIdx.length}:duration=first:normalize=0,atrim=0:${totalSec.toFixed(3)}[voice]`
          );
        }
      }

      // Background music — looped under narration, faded at both ends
      if (bgm?.objectKey) {
        const bgmPath = join(workDir, `bgm.${bgm.objectKey.split('.').pop() || 'mp3'}`);
        await writeFile(bgmPath, await getFileBuffer(bgm.objectKey));
        mixArgs.push('-stream_loop', '-1', '-i', rel(bgmPath));
        const fade = Math.max(0, totalSec - 3);
        mixFilters.push(
          `[${inIdx++}:a]volume=${bgm.volume},atrim=duration=${totalSec},afade=t=in:d=1,afade=t=out:st=${fade}:d=3[bg]`,
          `${voiceLabel}[bg]amix=inputs=2:duration=first:normalize=0[aout]`
        );
      } else {
        mixFilters.push(`${voiceLabel}anull[aout]`);
      }

      mixArgs.push(
        '-filter_complex', mixFilters.join(';\n'),
        '-map', '0:v', '-map', '[aout]',
        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart', 'output_final.mp4'
      );
      await runFfmpeg(mixArgs);
      await rm(outputPath);
      await rename(join(workDir, 'output_final.mp4'), outputPath);
    }

    onProgress?.(96);

    // --- 4. Upload to MinIO ---
    const mp4 = await readFile(outputPath);
    const objectKey = `chapters/${chapterId}/render_${aspect.replace(':', 'x')}.mp4`;
    const stored = await uploadFile(mp4, objectKey, `render_${aspect.replace(':', 'x')}.mp4`, 'video/mp4');

    onProgress?.(100);

    return { objectKey: stored.objectKey, url: stored.url, fileSize: stored.fileSize };
  } finally {
    // Cleanup temp directory
    await rm(workDir, { recursive: true, force: true }).catch(() => {});
  }
}
