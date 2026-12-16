/**
 * Scene image clean-up: parts of a page that should not appear in the video.
 *  - Cut bands remove a full-width horizontal strip (ads, credits, notes,
 *    huge blank gaps); the content below moves up to close the gap.
 *  - Hide boxes cover a rectangle (watermarks, site logos) with blur or a fill.
 * All values are fractions of the ORIGINAL image (0..1).
 */

export type CutBand = { top: number; bottom: number };
/** Left/right edge margins removed from the image (fractions of ORIGINAL width). */
export type CropX = { left: number; right: number };
export type HideMode = 'blur' | 'black' | 'white' | 'fill';
/** `fill` = auto-detected speech bubble painted with `color` (ellipse or rect). */
export type HideBox = {
  x: number;
  y: number;
  width: number;
  height: number;
  mode: HideMode;
  color?: string;
  shape?: 'ellipse' | 'rect';
  /** `fill` boxes: per-band "#left|#right" colours sampled beside the box (top → bottom), painted as horizontal gradients so the cover blends into the art. */
  rows?: string[];
};
/** A kept slice of the original image and where it lands in the cleaned image (original-height units). */
export type Segment = { start: number; end: number; offset: number };

const MIN_BAND = 0.002;
const MIN_KEPT = 0.02;
const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
const round5 = (n: number) => Math.round(n * 100000) / 100000;

export function normalizeCuts(cuts: CutBand[] | undefined | null): CutBand[] {
  const sorted = (cuts || [])
    .map((c) => ({ top: clamp01(Math.min(c.top, c.bottom)), bottom: clamp01(Math.max(c.top, c.bottom)) }))
    .filter((c) => c.bottom - c.top >= MIN_BAND)
    .sort((a, b) => a.top - b.top);

  const merged: CutBand[] = [];
  for (const c of sorted) {
    const last = merged[merged.length - 1];
    if (last && c.top <= last.bottom) last.bottom = Math.max(last.bottom, c.bottom);
    else merged.push({ ...c });
  }

  // Never allow the whole image to be cut away
  const removed = merged.reduce((s, c) => s + c.bottom - c.top, 0);
  if (1 - removed < MIN_KEPT) return [];
  return merged.map((c) => ({ top: round5(c.top), bottom: round5(c.bottom) }));
}

export function normalizeCropX(cropX: CropX | undefined | null): CropX {
  let left = clamp01(cropX?.left || 0);
  let right = clamp01(cropX?.right || 0);
  // Never allow the whole image width to be cropped away
  if (1 - left - right < MIN_KEPT) {
    const over = left + right - (1 - MIN_KEPT);
    left = Math.max(0, left - over / 2);
    right = Math.max(0, right - over / 2);
    if (1 - left - right < MIN_KEPT) return { left: 0, right: 0 };
  }
  return { left: round5(left), right: round5(right) };
}

export function normalizeHideBoxes(boxes: HideBox[] | undefined | null): HideBox[] {
  return (boxes || [])
    .map((b) => {
      const x = clamp01(b.x);
      const y = clamp01(b.y);
      return {
        x: round5(x),
        y: round5(y),
        width: round5(Math.min(1 - x, Math.max(0, b.width))),
        height: round5(Math.min(1 - y, Math.max(0, b.height))),
        mode: (['blur', 'black', 'white', 'fill'] as HideMode[]).includes(b.mode) ? b.mode : 'blur',
        ...(b.mode === 'fill' ? { color: /^#[0-9a-f]{6}$/i.test(b.color || '') ? b.color : '#ffffff', shape: b.shape === 'rect' ? 'rect' : 'ellipse', ...(Array.isArray(b.rows) && b.rows.length ? { rows: b.rows.filter((r: any) => /^#[0-9a-f]{6}\|#[0-9a-f]{6}$/i.test(r)).slice(0, 24) } : {}) } : {}),
      } as HideBox;
    })
    .filter((b) => b.width > 0.003 && b.height > 0.001);
}

export function keptSegments(cuts: CutBand[] | undefined | null): Segment[] {
  const segments: Segment[] = [];
  let cursor = 0;
  let offset = 0;
  for (const c of normalizeCuts(cuts)) {
    if (c.top > cursor) {
      segments.push({ start: cursor, end: c.top, offset });
      offset += c.top - cursor;
    }
    cursor = c.bottom;
  }
  if (cursor < 1) segments.push({ start: cursor, end: 1, offset });
  return segments;
}

/** Fraction of the original height that remains after cuts. */
export const keptFraction = (cuts: CutBand[] | undefined | null) =>
  keptSegments(cuts).reduce((s, seg) => s + seg.end - seg.start, 0);

/** Fraction of the original width that remains after left/right crop. */
export const keptXFraction = (cropX: CropX | undefined | null) => {
  const c = normalizeCropX(cropX);
  return 1 - c.left - c.right;
};

/** Row-level analysis shared by the gap/scene detectors — which rows are a
 *  single flat colour (panel gutters) and what that colour is. */
async function analyzeRows(src: string, iw: number, ih: number) {
  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.crossOrigin = 'anonymous';
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error('Image failed to load for analysis'));
    el.src = src;
  });

  const W = 120;
  const H = Math.min(6000, Math.max(1, Math.round((W * ih) / iw)));
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) throw new Error('Canvas not supported');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, W, H);
  ctx.drawImage(img, 0, 0, W, H);
  const { data } = ctx.getImageData(0, 0, W, H);

  const rowMean: number[] = new Array(H);
  const blank: boolean[] = new Array(H);
  for (let y = 0; y < H; y++) {
    const lum = (x: number) => {
      const i = (y * W + x) * 4;
      return 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    };
    let sum = 0;
    for (let x = 0; x < W; x++) sum += lum(x);
    const mean = sum / W;
    let deviating = 0;
    for (let x = 0; x < W; x++) if (Math.abs(lum(x) - mean) > 24) deviating++;
    rowMean[y] = mean;
    blank[y] = deviating <= W * 0.01;
  }
  return { blank, rowMean, W, H };
}

/**
 * Detect blank side margins (empty white/colour gutters on the left and right
 * edges) and return the cropX that removes them. Only uniform columns at the
 * very edges are cropped — content is never touched.
 */
export async function detectBlankSides(src: string, iw: number, ih: number): Promise<CropX> {
  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.crossOrigin = 'anonymous';
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error('Image failed to load for analysis'));
    el.src = src;
  });

  const H = 160;
  const W = Math.min(4000, Math.max(1, Math.round((H * iw) / ih)));
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) throw new Error('Canvas not supported');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, W, H);
  ctx.drawImage(img, 0, 0, W, H);
  const { data } = ctx.getImageData(0, 0, W, H);

  // A column is "blank" if nearly all of its pixels share one colour.
  const colBlank: boolean[] = new Array(W);
  for (let x = 0; x < W; x++) {
    const lum = (y: number) => {
      const i = (y * W + x) * 4;
      return 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    };
    let sum = 0;
    for (let y = 0; y < H; y++) sum += lum(y);
    const mean = sum / H;
    let deviating = 0;
    for (let y = 0; y < H; y++) if (Math.abs(lum(y) - mean) > 24) deviating++;
    colBlank[x] = deviating <= H * 0.01;
  }

  let left = 0;
  while (left < W && colBlank[left]) left++;
  let right = 0;
  while (right < W - left && colBlank[W - 1 - right]) right++;

  const minCols = Math.max(3, Math.round(W * 0.005)); // ignore sub-0.5% slivers
  return normalizeCropX({
    left: left >= minCols ? left / W : 0,
    right: right >= minCols ? right / W : 0,
  });
}

/**
 * Sample the colours beside a hide box so a `fill` box blends into the art:
 * returns `rows` ("#left|#right" per row, top → bottom across the box height)
 * plus a flat `color` fallback. Boxes on an edge mirror the inner edge's
 * colour so a side stripe gets covered by the panel's own edge colour.
 */
export async function sampleFillRows(
  src: string,
  iw: number,
  ih: number,
  box: { x: number; y: number; width: number; height: number },
  rowCount = 24
): Promise<{ rows: string[]; color: string }> {
  const img = await new Promise<HTMLImageElement>((resolve, reject) => {
    const el = new Image();
    el.crossOrigin = 'anonymous';
    el.onload = () => resolve(el);
    el.onerror = () => reject(new Error('Image failed to load for analysis'));
    el.src = src;
  });

  const W = 240;
  const H = Math.min(2000, Math.max(1, Math.round((W * ih) / iw)));
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) throw new Error('Canvas not supported');
  ctx.drawImage(img, 0, 0, W, H);
  const { data } = ctx.getImageData(0, 0, W, H);

  const hexAt = (x: number, y: number) => {
    const i = ((Math.min(H - 1, Math.max(0, Math.round(y))) * W) + Math.min(W - 1, Math.max(0, Math.round(x)))) * 4;
    return '#' + [data[i], data[i + 1], data[i + 2]].map((v) => v.toString(16).padStart(2, '0')).join('');
  };

  const bx0 = box.x * W;
  const bx1 = (box.x + box.width) * W;
  const by0 = box.y * H;
  const by1 = (box.y + box.height) * H;
  const atLeftEdge = bx0 < 1.5;
  const atRightEdge = bx1 > W - 1.5;
  const sxL = bx0 - 3;
  const sxR = bx1 + 2;

  const rows: string[] = [];
  for (let r = 0; r < rowCount; r++) {
    const y = by0 + ((r + 0.5) / rowCount) * Math.max(1, by1 - by0);
    const l = atLeftEdge ? hexAt(sxR, y) : hexAt(sxL, y);
    const rr = atRightEdge ? hexAt(sxL, y) : hexAt(sxR, y);
    rows.push(`${l}|${rr}`);
  }
  return { rows, color: rows[Math.floor(rows.length / 2)].split('|')[0] };
}

/** Runs of same-colour blank rows ≥ minRows tall, as {top, bottom} row pairs. */
function gapRuns(blank: boolean[], rowMean: number[], H: number, minRows: number) {
  const runs: { top: number; bottom: number }[] = [];
  for (let y = 0; y < H; ) {
    if (!blank[y]) {
      y++;
      continue;
    }
    let end = y;
    while (end < H && blank[end] && Math.abs(rowMean[end] - rowMean[y]) < 12) end++;
    if (end - y >= minRows) runs.push({ top: y, bottom: end });
    y = Math.max(end, y + 1);
  }
  return runs;
}

/**
 * Find large uniform gaps (empty space between webtoon panels) and return
 * cut bands that shrink each gap down to a small gutter.
 */
export async function detectBlankGaps(
  src: string,
  iw: number,
  ih: number,
  opts: { minGapWidths?: number; keepGutterWidths?: number } = {}
): Promise<CutBand[]> {
  const minGap = opts.minGapWidths ?? 0.3; // gap taller than 30% of image width
  const keep = opts.keepGutterWidths ?? 0.05; // leave a 5%-of-width gutter on each side

  const { blank, rowMean, W, H } = await analyzeRows(src, iw, ih);
  const rowsPerWidth = W; // 1 image-width of height == W rows at this scale
  const minRows = Math.round(minGap * rowsPerWidth);
  const keepRows = Math.round(keep * rowsPerWidth);
  const cuts: CutBand[] = [];

  for (const run of gapRuns(blank, rowMean, H, minRows)) {
    const top = run.top === 0 ? 0 : run.top + keepRows;
    const bottom = run.bottom === H ? H : run.bottom - keepRows;
    if (bottom > top) cuts.push({ top: top / H, bottom: bottom / H });
  }
  return normalizeCuts(cuts);
}

/**
 * Split a tall webtoon page into scene-sized segments at its panel gaps.
 * Returns kept ranges (fractions of the original image) top → bottom; a
 * page with no usable gaps yields a single full-image segment. Segments
 * shorter than ~60% of the image width merge into their neighbour.
 */
export async function detectSceneSegments(
  src: string,
  iw: number,
  ih: number,
  opts: { minGapWidths?: number } = {}
): Promise<CutBand[]> {
  const { blank, rowMean, W, H } = await analyzeRows(src, iw, ih);
  const minRows = Math.round((opts.minGapWidths ?? 0.18) * W);
  const runs = gapRuns(blank, rowMean, H, minRows);

  // Boundaries sit at gap midpoints, so each scene keeps half the gutter.
  const segs: { top: number; bottom: number }[] = [];
  let cursor = 0;
  for (const r of runs) {
    const mid = Math.round((r.top + r.bottom) / 2);
    if (mid > cursor) segs.push({ top: cursor, bottom: mid });
    cursor = mid;
  }
  if (cursor < H) segs.push({ top: cursor, bottom: H });
  if (segs.length <= 1) return [{ top: 0, bottom: 1 }];

  // Merge slivers (< ~60% of image-width tall) into a neighbour so thin
  // banner strips / SFX blocks don't become their own scene.
  const minSeg = Math.round(0.6 * W);
  const merged: { top: number; bottom: number }[] = [];
  for (const s of segs) {
    const last = merged[merged.length - 1];
    if (last && (last.bottom - last.top < minSeg || s.bottom - s.top < minSeg)) {
      last.bottom = s.bottom;
    } else {
      merged.push({ ...s });
    }
  }
  return merged.map((s) => ({ top: round5(s.top / H), bottom: round5(s.bottom / H) }));
}
