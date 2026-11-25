/**
 * Speech-bubble / caption-box detection (pure pixel logic, no DOM) so the
 * video never shows lettering — the narrator speaks instead.
 *
 * A bubble is a bright, low-saturation blob that does NOT touch the image
 * edge (page gutters do), is bubble-sized, is ringed by a dark outline and
 * contains dark text strokes. Detected boxes become auto-`fill` hide boxes
 * (fractions of the original image) painted with the colour of their
 * surroundings.
 */
import type { CutBand, HideBox } from '@/lib/video/cleanup';

const WHITE_LUM = 218;
const MAX_SAT = 38;
const DARK_LUM = 150;

export interface BubbleOpts {
  /** Extra padding around a detected bubble, fraction of image width. */
  pad?: number;
}

export function detectBubblesFromPixels(
  data: Uint8ClampedArray | Uint8Array,
  W: number,
  H: number,
  opts: BubbleOpts = {}
): HideBox[] {
  const N = W * H;
  const lum = new Uint8Array(N);
  const white = new Uint8Array(N);
  for (let i = 0; i < N; i++) {
    const r = data[i * 4], g = data[i * 4 + 1], b = data[i * 4 + 2];
    const l = 0.299 * r + 0.587 * g + 0.114 * b;
    lum[i] = l;
    white[i] = l >= WHITE_LUM && Math.max(r, g, b) - Math.min(r, g, b) <= MAX_SAT ? 1 : 0;
  }

  const label = new Int32Array(N);
  const stack = new Int32Array(N);
  const boxes: { x0: number; y0: number; x1: number; y1: number; count: number }[] = [];
  let next = 0;

  for (let start = 0; start < N; start++) {
    if (!white[start] || label[start]) continue;
    const id = ++next;
    let sp = 0;
    stack[sp++] = start;
    label[start] = id;
    let x0 = W, y0 = H, x1 = 0, y1 = 0, count = 0, edge = false;
    while (sp) {
      const p = stack[--sp];
      const x = p % W, y = (p / W) | 0;
      count++;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
      if (x === 0 || y === 0 || x === W - 1 || y === H - 1) edge = true;
      if (x > 0 && white[p - 1] && !label[p - 1]) { label[p - 1] = id; stack[sp++] = p - 1; }
      if (x < W - 1 && white[p + 1] && !label[p + 1]) { label[p + 1] = id; stack[sp++] = p + 1; }
      if (y > 0 && white[p - W] && !label[p - W]) { label[p - W] = id; stack[sp++] = p - W; }
      if (y < H - 1 && white[p + W] && !label[p + W]) { label[p + W] = id; stack[sp++] = p + W; }
    }
    if (edge) continue;
    const bw = x1 - x0 + 1, bh = y1 - y0 + 1;
    if (bw < W * 0.1 || bh < W * 0.04 || bw > W * 0.95 || bh > W * 0.8 || count < 120) continue;
    boxes.push({ x0, y0, x1, y1, count });
    (boxes[boxes.length - 1] as any).id = id;
  }

  const found: { x0: number; y0: number; x1: number; y1: number; rect: boolean }[] = [];
  for (const b of boxes as any[]) {
    const bw = b.x1 - b.x0 + 1, bh = b.y1 - b.y0 + 1;
    const fill = b.count / (bw * bh);
    if (fill < 0.5 || fill > 0.97) continue;

    // Dark outline: boundary pixels whose outside neighbour is dark
    let boundary = 0, dark = 0;
    for (let y = b.y0; y <= b.y1; y++) {
      for (let x = b.x0; x <= b.x1; x++) {
        const p = y * W + x;
        if (label[p] !== b.id) continue;
        const nb = [x > 0 ? p - 1 : -1, x < W - 1 ? p + 1 : -1, y > 0 ? p - W : -1, y < H - 1 ? p + W : -1];
        let isB = false, isDark = false;
        for (const q of nb) {
          if (q < 0 || label[q] === b.id) continue;
          isB = true;
          if (lum[q] < DARK_LUM) isDark = true;
        }
        if (isB) { boundary++; if (isDark) dark++; }
      }
    }
    if (!boundary || dark / boundary < 0.5) continue;

    // Text strokes inside (inner 80% of the box)
    const ix0 = b.x0 + Math.round(bw * 0.1), ix1 = b.x1 - Math.round(bw * 0.1);
    const iy0 = b.y0 + Math.round(bh * 0.1), iy1 = b.y1 - Math.round(bh * 0.1);
    let inner = 0, text = 0;
    for (let y = iy0; y <= iy1; y++) {
      for (let x = ix0; x <= ix1; x++) {
        inner++;
        if (lum[y * W + x] < DARK_LUM) text++;
      }
    }
    const tr = inner ? text / inner : 0;
    if (tr < 0.015 || tr > 0.4) continue;

    found.push({ x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1, rect: fill >= 0.82 });
  }

  const pad = Math.max(3, Math.round(W * (opts.pad ?? 0.02)));
  const padded = found.map((f) => ({
    x0: Math.max(0, f.x0 - pad),
    y0: Math.max(0, f.y0 - pad),
    x1: Math.min(W - 1, f.x1 + pad),
    y1: Math.min(H - 1, f.y1 + pad),
    rect: f.rect,
  }));

  // Merge overlapping boxes
  const merged: typeof padded = [];
  for (const b of padded) {
    const hit = merged.find((m) => b.x0 <= m.x1 && b.x1 >= m.x0 && b.y0 <= m.y1 && b.y1 >= m.y0);
    if (hit) {
      hit.x0 = Math.min(hit.x0, b.x0); hit.y0 = Math.min(hit.y0, b.y0);
      hit.x1 = Math.max(hit.x1, b.x1); hit.y1 = Math.max(hit.y1, b.y1);
      hit.rect = hit.rect && b.rect;
    } else merged.push({ ...b });
  }

  const hex = (n: number) => n.toString(16).padStart(2, '0');
  const med = (a: number[]) => (a.length ? a.sort((p, q) => p - q)[a.length >> 1] : 255);
  /** Median colour of a vertical strip beside the box, rows ya..yb; null if off-image. */
  const strip = (xa: number, xb: number, ya: number, yb: number): string | null => {
    const xs0 = Math.max(0, Math.min(xa, xb)), xs1 = Math.min(W - 1, Math.max(xa, xb));
    if (xs1 < xs0) return null;
    const c: number[][] = [[], [], []];
    for (let y = Math.max(0, ya); y <= Math.min(H - 1, yb); y++) {
      for (let x = xs0; x <= xs1; x++) {
        const i = (y * W + x) * 4;
        c[0].push(data[i]); c[1].push(data[i + 1]); c[2].push(data[i + 2]);
      }
    }
    return c[0].length ? `#${hex(med(c[0]))}${hex(med(c[1]))}${hex(med(c[2]))}` : null;
  };

  return merged.map((m) => {
    const N = 24;
    const h = m.y1 - m.y0 + 1;
    const rows: string[] = [];
    for (let i = 0; i < N; i++) {
      const ya = m.y0 + Math.floor((i * h) / N);
      const yb = Math.max(ya, m.y0 + Math.floor(((i + 1) * h) / N) - 1);
      const left = strip(m.x0 - 6, m.x0 - 3, ya, yb);
      const right = strip(m.x1 + 3, m.x1 + 6, ya, yb);
      rows.push(`${left || right || '#ffffff'}|${right || left || '#ffffff'}`);
    }
    return {
      x: m.x0 / W,
      y: m.y0 / H,
      width: (m.x1 - m.x0 + 1) / W,
      height: h / H,
      mode: 'fill',
      color: rows[rows.length >> 1].split('|')[0],
      shape: m.rect ? 'rect' : 'ellipse',
      rows,
    } as HideBox;
  });
}

const isWhiteHex = (hex?: string) => {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || '');
  if (!m) return false;
  const [r, g, b] = [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
  return 0.299 * r + 0.587 * g + 0.114 * b >= 238 && Math.max(r, g, b) - Math.min(r, g, b) <= 14;
};

export interface BubbleCleanup {
  /** Bubbles over artwork - painted over with their surroundings. */
  hideBoxes: HideBox[];
  /** Pure-white bands (bubbles on white background + white gutters) removed from the video. */
  cuts: CutBand[];
}

/**
 * Bubble clean-up for the video: bubbles sitting on a white page background
 * are removed WITH the white space around them (cut bands - no white shapes
 * left behind); bubbles over artwork are painted over with the colour around
 * them. Fractions of the original image.
 */
export function bubbleCleanupFromPixels(data: Uint8ClampedArray | Uint8Array, W: number, H: number): BubbleCleanup {
  const boxes = detectBubblesFromPixels(data, W, H);
  const onWhite = boxes.filter((b) => (b.rows || []).every((r) => isWhiteHex(r.split('|')[0]) && isWhiteHex(r.split('|')[1])));
  const hideBoxes = boxes;

  // A row is "white" when (almost) every pixel is white, ignoring on-white bubbles
  const blank = new Uint8Array(H);
  for (let y = 0; y < H; y++) {
    const spans = boxes
      .filter((b) => y >= b.y * H - 2 && y <= (b.y + b.height) * H + 2)
      .map((b) => [b.x * W - 2, (b.x + b.width) * W + 2]);
    let bad = 0;
    for (let x = 0; x < W; x++) {
      if (spans.some(([a, z]) => x >= a && x <= z)) continue;
      const i = (y * W + x) * 4;
      const r = data[i], g = data[i + 1], bl = data[i + 2];
      if (0.299 * r + 0.587 * g + 0.114 * bl < 235 || Math.max(r, g, bl) - Math.min(r, g, bl) > 30) bad++;
    }
    blank[y] = bad <= W * 0.03 ? 1 : 0;
  }

  const cuts: CutBand[] = [];
  for (let y = 0; y < H; ) {
    if (!blank[y]) {
      y++;
      continue;
    }
    let end = y;
    while (end < H && blank[end]) end++;
    const hasBubble = boxes.some((b) => b.y * H < end && (b.y + b.height) * H > y);
    if (hasBubble || end - y >= W * 0.1) cuts.push({ top: y / H, bottom: end / H });
    y = end;
  }
  return { hideBoxes, cuts };
}

/** Browser wrapper: load the image, downscale, detect. */
export async function detectBubbleCleanup(src: string, iw: number, ih: number): Promise<BubbleCleanup> {
  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.crossOrigin = 'anonymous';
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error('Image failed to load for bubble detection'));
    el.src = src;
  });
  const W = 320;
  const H = Math.min(7000, Math.max(1, Math.round((W * ih) / iw)));
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) throw new Error('Canvas not supported');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, W, H);
  ctx.drawImage(img, 0, 0, W, H);
  return bubbleCleanupFromPixels(ctx.getImageData(0, 0, W, H).data, W, H);
}
