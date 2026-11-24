/**
 * Split a page's story across detected scene segments, proportional to each
 * segment's weight (usually its image height). Sentence-aware — falls back
 * to word chunks when the story has no sentence breaks.
 * Pure function — safe to import from both client and server code.
 */
export function splitStoryForSegments(story: string, weights: number[]): string[] {
  const k = weights.length;
  if (k === 0) return [];
  const text = story.trim();
  if (!text) return new Array(k).fill('');

  let parts = text
    .split(/(?<=[.!?।…]['"”’)]?)\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= 1) {
    const words = text.split(/\s+/).filter(Boolean);
    parts = [];
    for (let i = 0; i < words.length; i += 14) parts.push(words.slice(i, i + 14).join(' '));
    if (!parts.length) parts = [text];
  }

  // Cumulative-weight windows: sentence i lands in the segment whose share
  // of the image contains its fractional position — contiguous order kept,
  // and every segment gets a share whenever sentences ≥ segments.
  const cumW: number[] = [];
  let acc = 0;
  for (const w of weights) {
    acc += Math.max(0.001, w);
    cumW.push(acc);
  }
  // More scenes than sentences: break sentences into clauses/word groups so
  // every scene still gets narration.
  if (parts.length < k) {
    const words = parts.join(' ').split(/\s+/).filter(Boolean);
    const size = Math.max(1, Math.ceil(words.length / k));
    parts = [];
    for (let i = 0; i < words.length; i += size) parts.push(words.slice(i, i + size).join(' '));
  }
  const out: string[] = new Array(k).fill('');
  const n = parts.length;
  parts.forEach((sentence, i) => {
    const pos = ((i + 0.5) / n) * acc;
    let seg = cumW.findIndex((c) => pos <= c);
    if (seg < 0) seg = k - 1;
    out[seg] = (out[seg] ? out[seg] + ' ' : '') + sentence;
  });
  return out;
}
