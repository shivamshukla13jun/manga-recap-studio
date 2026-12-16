/**
 * MP4 export — renders the composition frame-by-frame on a canvas and encodes
 * with WebCodecs via mediabunny. Scene audio is mixed into one AAC track.
 * Fully client-side, no license/watermark.
 */
import {
  Output,
  Mp4OutputFormat,
  BufferTarget,
  CanvasSource,
  AudioBufferSource,
  QUALITY_HIGH,
} from 'mediabunny';
import { FPS, FRAME_SIZE } from './camera';
import { computeTimeline } from './project';
import type { VideoScene, WebtoonVideoProps } from './project';
import { drawCompositionFrame, makeCanvas } from './canvasRender';

export type RenderProgress = { frame: number; total: number };

/** Load a scene image once; used by both preview and export. */
export function loadSceneImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.referrerPolicy = 'no-referrer';
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load ${src.slice(0, 80)}`));
    img.src = src;
  });
}

export async function preloadSceneImages(scenes: VideoScene[]) {
  const map = new Map<string, HTMLImageElement>();
  await Promise.all(
    scenes.map(async (s) => {
      if (!map.has(s.src)) map.set(s.src, await loadSceneImage(s.src));
    })
  );
  return map;
}

/** Decode + clean (RNNoise) + mix every scene's narration into one AudioBuffer. */
async function mixAudio(
  scenes: VideoScene[],
  starts: number[],
  totalSec: number,
  bgm?: { url: string; volume: number },
  masterAudioUrl?: string
): Promise<AudioBuffer | null> {
  const withAudio = scenes
    .map((s, i) => ({ url: s.audioUrl, offsetSec: starts[i] / FPS, durSec: s.durationInFrames / FPS }))
    .filter((x): x is { url: string; offsetSec: number; durSec: number } => Boolean(x.url));
  if (!withAudio.length && !masterAudioUrl && !bgm?.url) return null;

  const sr = 44100;
  const off = new OfflineAudioContext(2, Math.max(1, Math.ceil(totalSec * sr)), sr);

  if (masterAudioUrl) {
    // Master track — already enhanced + timed to the video, plays from t=0.
    try {
      const buf = await fetch(masterAudioUrl, { cache: 'reload' }).then((r) => r.arrayBuffer());
      const track = await off.decodeAudioData(buf);
      const src = off.createBufferSource();
      src.buffer = track;
      src.connect(off.destination);
      src.start(0, 0, totalSec);
    } catch {
      // master missing/unreadable — fall through to per-scene clips below
      for (const { url, offsetSec } of withAudio) {
        try {
          const buf = await fetch(url, { cache: 'reload' }).then((r) => r.arrayBuffer());
          const audio = await cleanAudioWeb(buf, off);
          const src = off.createBufferSource();
          src.buffer = audio;
          src.connect(off.destination);
          src.start(offsetSec);
        } catch {}
      }
    }
  } else {
    await Promise.all(
      withAudio.map(async ({ url, offsetSec }) => {
      try {
        const buf = await fetch(url, { cache: 'reload' }).then((r) => r.arrayBuffer());
        const audio = await cleanAudioWeb(buf, off);
        const src = off.createBufferSource();
        src.buffer = audio;
        src.connect(off.destination);
        src.start(offsetSec);
      } catch {
        // skip undecodable audio — the track still renders
      }
    })
    );
  }

  // Background music — looped for the video's length, faded in/out, under narration.
  if (bgm?.url) {
    try {
      const buf = await fetch(bgm.url, { cache: 'reload' }).then((r) => r.arrayBuffer());
      const track = await off.decodeAudioData(buf);
      const src = off.createBufferSource();
      src.buffer = track;
      src.loop = true;
      const g = off.createGain();
      const v = Math.max(0, Math.min(1, bgm.volume));
      g.gain.setValueAtTime(0, 0);
      g.gain.linearRampToValueAtTime(v, 1); // fade in 1s
      g.gain.setValueAtTime(v, Math.max(1, totalSec - 3));
      g.gain.linearRampToValueAtTime(0, totalSec); // fade out 3s
      src.connect(g).connect(off.destination);
      src.start(0, 0, totalSec);
    } catch {
      // bgm unavailable — narration-only export
    }
  }
  return off.startRendering();
}

/**
 * Browser-side audio cleanup matching the server pipeline (lib/audioClean.ts):
 * decode → resample 48kHz mono + rumble cut → RNNoise + VAD gate → loudness
 * normalize → trim leading silence. Falls back to the raw decode on error.
 */
async function cleanAudioWeb(buf: ArrayBuffer, ctx: BaseAudioContext): Promise<AudioBuffer> {
  const decoded = await ctx.decodeAudioData(buf.slice(0));
  try {
    // 1. Resample to 48kHz mono + highpass via a 1-ch OfflineAudioContext
    const prep = new OfflineAudioContext(1, decoded.duration * 48000 + 480, 48000);
    const src = prep.createBufferSource();
    src.buffer = decoded;
    const hp = prep.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.value = 80;
    src.connect(hp).connect(prep.destination);
    src.start(0);
    const mono = await prep.startRendering();

    // 2. RNNoise + VAD gate (removes noise, hiss, breaths)
    const { denoisePcm } = await import('@/lib/rnnoise');
    const pcm = Float32Array.from(mono.getChannelData(0));
    const cleaned = await denoisePcm(pcm);

    // 3. Loudness normalize to ~-16 LUFS-ish (RMS target on voice frames)
    let sum = 0;
    for (let i = 0; i < cleaned.length; i++) sum += cleaned[i] * cleaned[i];
    const rms = Math.sqrt(sum / Math.max(1, cleaned.length));
    const target = 0.158; // ≈ -16 dBFS RMS
    if (rms > 0.0001) {
      const g = Math.min(6, target / rms);
      for (let i = 0; i < cleaned.length; i++) cleaned[i] = Math.max(-1, Math.min(1, cleaned[i] * g));
    }

    // 4. Trim leading silence (below -48dBFS)
    let first = 0;
    while (first < cleaned.length && Math.abs(cleaned[first]) < 0.004) first++;

    const out = new AudioBuffer({ length: cleaned.length - first, sampleRate: 48000, numberOfChannels: 1 });
    out.copyToChannel(cleaned.slice(first), 0);
    return out;
  } catch {
    return decoded; // cleaning unavailable (wasm/network) — use raw audio
  }
}

export async function renderVideoToBlob(
  props: WebtoonVideoProps,
  onProgress?: (p: RenderProgress) => void,
  signal?: AbortSignal
): Promise<Blob> {
  const { width: FW, height: FH } = FRAME_SIZE[props.aspect];
  const { durationInFrames } = computeTimeline(props.scenes);
  const totalSec = durationInFrames / FPS;

  const images = await preloadSceneImages(props.scenes);
  const audioBuffer = await mixAudio(props.scenes, computeTimeline(props.scenes).starts, totalSec, props.bgm, props.masterAudioUrl);

  const canvas = makeCanvas(FW, FH);
  const ctx = canvas.getContext('2d')!;

  const target = new BufferTarget();
  const output = new Output({ format: new Mp4OutputFormat(), target });
  const videoSource = new CanvasSource(canvas, { codec: 'avc', bitrate: 10_000_000 });
  output.addVideoTrack(videoSource);
  const audioSource = audioBuffer
    ? new AudioBufferSource({ codec: 'aac', bitrate: 192_000 })
    : null;
  if (audioSource) output.addAudioTrack(audioSource);
  await output.start();

  const scratch = {};
  for (let f = 0; f < durationInFrames; f++) {
    if (signal?.aborted) {
      await output.cancel().catch(() => {});
      throw new Error('Render aborted');
    }
    drawCompositionFrame(ctx, props, f, images as any, scratch);
    await videoSource.add(f / FPS, 1 / FPS);
    onProgress?.({ frame: f + 1, total: durationInFrames });
  }
  videoSource.close?.();
  if (audioSource && audioBuffer) await audioSource.add(audioBuffer);
  audioSource?.close?.();
  await output.finalize();

  if (!target.buffer) throw new Error('Encode produced no output');
  return new Blob([target.buffer], { type: 'video/mp4' });
}
