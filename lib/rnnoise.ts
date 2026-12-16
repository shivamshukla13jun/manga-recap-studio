/**
 * RNNoise neural denoiser — shared between the Node render pipeline and the
 * browser exporter (@echogarden/rnnoise-wasm is an emscripten build that runs
 * in both). Removes background noise AND breath sounds (the model classifies
 * breath as non-speech); a VAD gate then squashes whatever is left in pauses.
 *
 * Input/output convention: Float32Array of mono 48kHz samples in [-1, 1].
 */
// @ts-ignore — package ships no TypeScript declarations
import RnnoiseModuleFactory from '@echogarden/rnnoise-wasm';

let modPromise: Promise<any> | null = null;

function getModule(): Promise<any> {
  if (!modPromise) {
    // Browser: the emscripten loader resolves rnnoise.wasm relative to the
    // bundle URL, which doesn't exist under Next — serve it from /public.
    const isBrowser = typeof window !== 'undefined';
    modPromise = RnnoiseModuleFactory(
      isBrowser ? { locateFile: () => '/rnnoise.wasm' } : {}
    );
  }
  return modPromise;
}

const PCM_SCALE = 32767;

/**
 * Denoise a mono 48kHz Float32Array [-1..1].
 * - RNNoise removes steady + non-stationary noise
 * - VAD gate squashes breath/dead-noise remnants in pauses
 * - Pause compaction: low-VAD runs longer than ~350ms (silence, breathing,
 *   hesitations) are CUT down to ~200ms — dead air is removed, not just muted
 */
export async function denoisePcm(samples: Float32Array): Promise<Float32Array> {
  const mod = await getModule();
  const frameSize: number = mod._rnnoise_get_frame_size(); // 480 @48kHz = 10ms
  const state = mod._rnnoise_create();
  const inPtr = mod._malloc(frameSize * 4);
  const outPtr = mod._malloc(frameSize * 4);

  const VAD_SPEECH = 0.3;
  const KEEP_PAUSE_FRAMES = 20; // leave max 200ms of any pause
  const FADE_FRAMES = 4;        // 40ms cross-fade around each cut

  try {
    const frame = new Float32Array(frameSize);
    const frames: Float32Array[] = [];
    const vads: number[] = [];
    const heapIn = inPtr / 4;
    const heapOut = outPtr / 4;

    for (let i = 0; i < samples.length; i += frameSize) {
      const n = Math.min(frameSize, samples.length - i);
      frame.fill(0);
      for (let j = 0; j < n; j++) frame[j] = samples[i + j] * PCM_SCALE;
      mod.HEAPF32.set(frame, heapIn);
      vads.push(mod._rnnoise_process_frame(state, outPtr, inPtr));
      const res = new Float32Array(n);
      res.set(mod.HEAPF32.subarray(heapOut, heapOut + n));
      for (let j = 0; j < n; j++) res[j] /= PCM_SCALE;
      frames.push(res);
    }

    // Decide which frames to emit: speech + the first KEEP_PAUSE_FRAMES of
    // each pause run; the rest of a long pause is dropped entirely.
    const keep: { pcm: Float32Array; speech: boolean }[] = [];
    let pauseRun = 0;
    for (let f = 0; f < frames.length; f++) {
      const speech = vads[f] > VAD_SPEECH;
      if (speech) {
        pauseRun = 0;
        keep.push({ pcm: frames[f], speech: true });
      } else {
        pauseRun++;
        if (pauseRun <= KEEP_PAUSE_FRAMES) keep.push({ pcm: frames[f], speech: false });
      }
    }

    // Emit with VAD gate + boundary fades so cuts don't click.
    const total = keep.reduce((a, k) => a + k.pcm.length, 0);
    const out = new Float32Array(total);
    let pos = 0;
    let gain = 1;
    for (let f = 0; f < keep.length; f++) {
      const k = keep[f];
      const target = k.speech ? 1 : 0.03;
      const rate = target > gain ? 0.34 : 0.14;
      gain += (target - gain) * rate;
      for (let j = 0; j < k.pcm.length; j++) out[pos + j] = k.pcm[j] * gain;
      pos += k.pcm.length;
    }

    // Short fade-in at the very start and fade-out at the very end.
    const fadeIn = Math.min(FADE_FRAMES * frameSize, out.length);
    for (let i = 0; i < fadeIn; i++) out[i] *= i / fadeIn;
    const fadeOut = Math.min(FADE_FRAMES * frameSize, out.length);
    for (let i = 0; i < fadeOut; i++) out[out.length - 1 - i] *= i / fadeOut;

    return out;
  } finally {
    mod._rnnoise_destroy(state);
    mod._free(inPtr);
    mod._free(outPtr);
  }
}
