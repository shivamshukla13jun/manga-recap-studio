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
    if (words.length >= k) {
      // exactly k contiguous word groups -> every scene gets some narration
      parts = [];
      for (let i = 0; i < k; i++) {
        parts.push(words.slice(Math.round((i * words.length) / k), Math.round(((i + 1) * words.length) / k)).join(' '));
      }
    } else {
      parts = words;
    }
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

/**
 * Give every empty entry some text without any AI. Each run of consecutive
 * empty scenes shares the text of the neighbour right before it (or right after
 * it when the run starts the list): that neighbour's words are split evenly
 * between it and the empty scenes, in reading order. Runs that have no donor
 * with enough words stay empty.
 */
export function fillGaps(texts: string[]): string[] {
  const out = texts.map((t) => (t || '').trim());
  const words = (t: string) => t.split(/\s+/).filter(Boolean);
  const n = out.length;
  let i = 0;
  while (i < n) {
    if (out[i]) {
      i++;
      continue;
    }
    let j = i;
    while (j < n && !out[j]) j++; // empties are i..j-1
    const count = j - i;
    const before = i > 0 && out[i - 1] ? i - 1 : -1;
    const after = j < n && out[j] ? j : -1;
    const donor = before >= 0 ? before : after;
    if (donor >= 0) {
      const w = words(out[donor]);
      const groups = Math.min(count + 1, w.length);
      const chunks: string[] = [];
      for (let g = 0; g < groups; g++) {
        chunks.push(w.slice(Math.round((g * w.length) / groups), Math.round(((g + 1) * w.length) / groups)).join(' '));
      }
      if (donor === before) {
        out[donor] = chunks[0];
        for (let g = 1; g < groups; g++) out[i + g - 1] = chunks[g];
      } else {
        for (let g = 0; g < groups - 1; g++) out[i + g] = chunks[g];
        out[donor] = chunks[groups - 1];
      }
    }
    i = j;
  }
  // Still gaps although there are enough words overall: re-divide everything evenly
  if (out.some((t) => !t)) {
    const all = words(out.join(' '));
    if (all.length >= n) {
      return out.map((_, g) => all.slice(Math.round((g * all.length) / n), Math.round(((g + 1) * all.length) / n)).join(' '));
    }
  }
  return out;
}
