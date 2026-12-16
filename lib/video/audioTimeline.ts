/* ------------------------------------------------------------------ */
/* Shared render timeline — the exact scene-start offsets the ffmpeg    */
/* renderer uses, so a pre-built master audio lands on the same frames. */
/* ------------------------------------------------------------------ */

export const TRANS_DUR = 0.5; // transition duration in seconds
export const CHUNK = 12;

/**
 * Split scene indices into render chunks — same rule as ffmpegRender:
 * prefer boundaries where the next scene's transition is 'none'.
 * Returns chunk start indices.
 */
export function chunkStarts(count: number, transitions: string[]): number[] {
  const bounds: number[] = [];
  let start = 0;
  while (start < count) {
    bounds.push(start);
    let end = Math.min(start + CHUNK, count);
    while (end < count && end < start + CHUNK + 4 && transitions[end] !== 'none') {
      end++;
    }
    start = end;
  }
  return bounds;
}

/**
 * Global scene-start offsets (seconds) + total duration — identical to
 * ffmpegRender's per-chunk math: within a chunk each non-'none' transition
 * overlaps the previous scene by TRANS_DUR; chunk boundaries are hard cuts.
 */
export function globalStarts(
  durSecs: number[],
  transitions: string[]
): { starts: number[]; totalSec: number } {
  const starts = new Array(durSecs.length).fill(0);
  const isChunkStart = new Set(chunkStarts(durSecs.length, transitions));
  let t = 0;
  for (let i = 0; i < durSecs.length; i++) {
    starts[i] = t;
    const overlap =
      i + 1 < durSecs.length && transitions[i + 1] !== 'none' && !isChunkStart.has(i + 1)
        ? TRANS_DUR
        : 0;
    t += durSecs[i] - overlap;
  }
  return { starts, totalSec: t };
}
