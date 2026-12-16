'use client';

import React, { useState } from 'react';
import { Eraser, Loader2, Scissors, Square, Timer, Wand2, X } from 'lucide-react';
import {
  CropX,
  CutBand,
  HideBox,
  HideMode,
  detectBlankGaps,
  detectBlankSides,
  keptFraction,
  keptXFraction,
  normalizeCropX,
  normalizeCuts,
  normalizeHideBoxes,
  sampleFillRows,
} from '@/lib/video/cleanup';

interface Props {
  src: string;
  /** Same-origin URL used for pixel analysis (auto-cut). */
  analysisSrc: string;
  imageWidth: number;
  /** Original image height (before cuts). */
  imageHeight: number;
  cuts: CutBand[];
  /** Left/right edge margins cropped off (fractions of ORIGINAL width). */
  cropX?: CropX;
  hideBoxes: HideBox[];
  onChange: (next: { cuts: CutBand[]; cropX: CropX; hideBoxes: HideBox[] }) => void;
  onRefitDuration?: () => void;
}

type Tool = 'cut' | 'hide' | 'sides';
const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

const BAND_STYLE: React.CSSProperties = {
  backgroundImage:
    'repeating-linear-gradient(135deg, rgba(239,68,68,0.55) 0 8px, rgba(127,29,29,0.55) 8px 16px)',
};
const BOX_FILL: Record<HideMode, string> = {
  blur: 'rgba(245,158,11,0.35)',
  black: 'rgba(0,0,0,0.85)',
  white: 'rgba(255,255,255,0.85)',
  fill: 'rgba(34,211,238,0.35)',
};

export default function SceneCleanupEditor({
  src,
  analysisSrc,
  imageWidth: iw,
  imageHeight: ih,
  cuts,
  cropX = { left: 0, right: 0 },
  hideBoxes,
  onChange,
  onRefitDuration,
}: Props) {
  const [tool, setTool] = useState<Tool>('cut');
  const [hideMode, setHideMode] = useState<HideMode>('blur');
  const [detecting, setDetecting] = useState(false);
  const imgBoxRef = React.useRef<HTMLDivElement>(null);

  const toFrac = (clientX: number, clientY: number) => {
    const r = imgBoxRef.current!.getBoundingClientRect();
    return { fx: clamp01((clientX - r.left) / r.width), fy: clamp01((clientY - r.top) / r.height) };
  };

  /**
   * Generic drag: `compute` maps the pointer position to the next state. The
   * state is normalised (sorted / merged) only when the drag ends so indexes
   * stay stable while dragging.
   */
  const drag = (
    e: React.PointerEvent,
    compute: (
      p: { fx: number; fy: number },
      origin: { fx: number; fy: number }
    ) => { cuts: CutBand[]; cropX: CropX; hideBoxes: HideBox[] },
    after?: (final: { cuts: CutBand[]; cropX: CropX; hideBoxes: HideBox[] }) => void
  ) => {
    e.preventDefault();
    e.stopPropagation();
    if (!imgBoxRef.current) return;
    const origin = toFrac(e.clientX, e.clientY);
    let latest = { cuts, cropX, hideBoxes };
    const onMove = (ev: PointerEvent) => {
      latest = compute(toFrac(ev.clientX, ev.clientY), origin);
      onChange(latest);
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      const final = {
        cuts: normalizeCuts(latest.cuts),
        cropX: normalizeCropX(latest.cropX),
        hideBoxes: normalizeHideBoxes(latest.hideBoxes),
      };
      onChange(final);
      after?.(final);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const startDraw = (e: React.PointerEvent) => {
    if (tool === 'cut') {
      drag(e, (p, o) => ({
        cuts: [...cuts, { top: Math.min(o.fy, p.fy), bottom: Math.max(o.fy, p.fy) }],
        cropX,
        hideBoxes,
      }));
    } else if (tool === 'sides') {
      // Drag from the left/right edge inward to crop that side.
      const side: 'left' | 'right' = toFrac(e.clientX, e.clientY).fx < 0.5 ? 'left' : 'right';
      drag(e, (p) => ({
        cuts,
        cropX:
          side === 'left'
            ? { ...cropX, left: Math.min(0.95 - cropX.right, p.fx) }
            : { ...cropX, right: Math.min(0.95 - cropX.left, 1 - p.fx) },
        hideBoxes,
      }));
    } else {
      drag(e, (p, o) => ({
        cuts,
        cropX,
        hideBoxes: [
          ...hideBoxes,
          {
            x: Math.min(o.fx, p.fx),
            y: Math.min(o.fy, p.fy),
            width: Math.abs(p.fx - o.fx),
            height: Math.abs(p.fy - o.fy),
            mode: hideMode,
            ...(hideMode === 'fill' ? { shape: 'rect' as const } : {}),
          },
        ],
      }),
      hideMode === 'fill'
        ? (final) => setBoxFillColors(final.hideBoxes.length - 1, final.hideBoxes)
        : undefined);
    }
  };

  const dragBandEdge = (e: React.PointerEvent, idx: number, edge: 'top' | 'bottom') =>
    drag(e, (p) => ({ cuts: cuts.map((c, i) => (i === idx ? { ...c, [edge]: p.fy } : c)), cropX, hideBoxes }));

  const moveBand = (e: React.PointerEvent, idx: number) => {
    const c0 = cuts[idx];
    const h = c0.bottom - c0.top;
    drag(e, (p, o) => {
      const top = Math.min(1 - h, Math.max(0, c0.top + p.fy - o.fy));
      return { cuts: cuts.map((c, i) => (i === idx ? { top, bottom: top + h } : c)), cropX, hideBoxes };
    });
  };

  const moveBox = (e: React.PointerEvent, idx: number) => {
    const b0 = hideBoxes[idx];
    drag(e, (p, o) => ({
      cuts,
      cropX,
      hideBoxes: hideBoxes.map((b, i) =>
        i === idx
          ? {
              ...b,
              x: Math.min(1 - b0.width, Math.max(0, b0.x + p.fx - o.fx)),
              y: Math.min(1 - b0.height, Math.max(0, b0.y + p.fy - o.fy)),
            }
          : b
      ),
    }));
  };

  const resizeBox = (e: React.PointerEvent, idx: number) => {
    const b0 = hideBoxes[idx];
    drag(e, (p) => ({
      cuts,
      cropX,
      hideBoxes: hideBoxes.map((b, i) =>
        i === idx ? { ...b, width: Math.max(0.01, p.fx - b0.x), height: Math.max(0.002, p.fy - b0.y) } : b
      ),
    }));
  };

  const handleAutoCut = async () => {
    setDetecting(true);
    try {
      const found = await detectBlankGaps(analysisSrc, iw, ih);
      if (found.length === 0) alert('No large blank gaps found on this page.');
      else onChange({ cuts: normalizeCuts([...cuts, ...found]), cropX, hideBoxes });
    } catch (e: any) {
      alert(e.message || 'Auto-cut failed');
    } finally {
      setDetecting(false);
    }
  };

  const handleAutoSides = async () => {
    setDetecting(true);
    try {
      const found = await detectBlankSides(analysisSrc, iw, ih);
      if (!found.left && !found.right) alert('No blank side margins found on this page.');
      else onChange({ cuts, cropX: normalizeCropX({ left: Math.max(cropX.left, found.left), right: Math.max(cropX.right, found.right) }), hideBoxes });
    } catch (e: any) {
      alert(e.message || 'Auto-crop failed');
    } finally {
      setDetecting(false);
    }
  };

  const dragCropEdge = (e: React.PointerEvent, edge: 'left' | 'right') =>
    drag(e, (p) => ({
      cuts,
      cropX:
        edge === 'left'
          ? { ...cropX, left: Math.min(0.95 - cropX.right, p.fx) }
          : { ...cropX, right: Math.min(0.95 - cropX.left, 1 - p.fx) },
      hideBoxes,
    }));

  /** Sample colours beside box `idx` and set its fill rows/color (edge-blend). */
  const setBoxFillColors = async (idx: number, boxes: HideBox[] = hideBoxes) => {
    const b = boxes[idx];
    if (!b) return;
    try {
      const { rows, color } = await sampleFillRows(analysisSrc, iw, ih, b);
      onChange({
        cuts,
        cropX,
        hideBoxes: boxes.map((x, j) => (j === idx ? { ...x, rows, color, shape: x.shape || 'rect' } : x)),
      });
    } catch {
      // sampling failed — box keeps its flat colour
    }
  };

  /** Detect blank side margins and COVER them with edge-blended fill boxes
      (keeps the image wide — colours extend from the panel edge). */
  const handleCoverSideStripes = async () => {
    setDetecting(true);
    try {
      const sides = await detectBlankSides(analysisSrc, iw, ih);
      if (!sides.left && !sides.right) {
        alert('No blank side stripes found — draw a Hide Box over the stripe and set its mode to Edge fill.');
        return;
      }
      const next: HideBox[] = [...hideBoxes];
      if (sides.left) next.push({ x: 0, y: 0, width: sides.left, height: 1, mode: 'fill', shape: 'rect' });
      if (sides.right) next.push({ x: 1 - sides.right, y: 0, width: sides.right, height: 1, mode: 'fill', shape: 'rect' });
      const added = next.length - hideBoxes.length;
      const boxes = await Promise.all(
        next.map(async (b, i) =>
          i >= hideBoxes.length ? { ...b, ...(await sampleFillRows(analysisSrc, iw, ih, b)) } : b
        )
      );
      onChange({ cuts, cropX, hideBoxes: boxes });
      if (!added) alert('No side stripes found.');
    } catch (e: any) {
      alert(e.message || 'Side-stripe detection failed');
    } finally {
      setDetecting(false);
    }
  };

  const removedPct = Math.round((1 - keptFraction(cuts)) * 1000) / 10;
  const croppedPct = Math.round((1 - keptXFraction(cropX)) * 1000) / 10;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex bg-neutral-950 rounded-lg p-0.5 border border-neutral-800">
          <button
            type="button"
            onClick={() => setTool('cut')}
            className={`px-2.5 py-1 rounded-md text-[11px] font-bold flex items-center space-x-1 ${
              tool === 'cut' ? 'bg-red-600 text-white' : 'text-neutral-400 hover:text-white'
            }`}
          >
            <Scissors className="w-3 h-3" />
            <span>Cut Band</span>
          </button>
          <button
            type="button"
            onClick={() => setTool('hide')}
            className={`px-2.5 py-1 rounded-md text-[11px] font-bold flex items-center space-x-1 ${
              tool === 'hide' ? 'bg-amber-600 text-white' : 'text-neutral-400 hover:text-white'
            }`}
          >
            <Square className="w-3 h-3" />
            <span>Hide Box</span>
          </button>
          <button
            type="button"
            onClick={() => setTool('sides')}
            className={`px-2.5 py-1 rounded-md text-[11px] font-bold flex items-center space-x-1 ${
              tool === 'sides' ? 'bg-emerald-600 text-white' : 'text-neutral-400 hover:text-white'
            }`}
          >
            <Scissors className="w-3 h-3 rotate-90" />
            <span>Crop Sides</span>
          </button>
        </div>
        {tool === 'hide' && (
          <select
            value={hideMode}
            onChange={(e) => setHideMode(e.target.value as HideMode)}
            className="bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-1 text-[11px] text-white focus:outline-none focus:border-indigo-500"
          >
            <option value="blur">Blur</option>
            <option value="black">Black fill</option>
            <option value="white">White fill</option>
            <option value="fill">Edge fill (blend into art)</option>
          </select>
        )}
      </div>

      <div className="relative h-[420px] overflow-y-auto overflow-x-hidden bg-neutral-950 rounded-xl border border-neutral-800">
        <div className="py-3 px-2">
          <div
            ref={imgBoxRef}
            onPointerDown={startDraw}
            className={`relative select-none ${tool === 'cut' ? 'cursor-row-resize' : tool === 'sides' ? 'cursor-col-resize' : 'cursor-crosshair'}`}
          >
            <img
              src={src}
              alt="Original page"
              referrerPolicy="no-referrer"
              draggable={false}
              className="block w-full h-auto pointer-events-none select-none"
            />

            {/* Left/right crop — dimmed removed regions + draggable inner edges */}
            {(cropX.left > 0 || tool === 'sides') && (
              <div
                className="absolute top-0 left-0 h-full"
                style={{ width: `${cropX.left * 100}%`, ...BAND_STYLE }}
              >
                {cropX.left > 0 && (
                  <>
                    <span className="absolute top-0.5 left-1 bg-emerald-600 text-white text-[9px] font-bold px-1.5 py-0.5 rounded select-none">
                      CROPPED
                    </span>
                    <div
                      onPointerDown={(e) => dragCropEdge(e, 'left')}
                      className="absolute top-0 -right-2 w-4 h-full cursor-ew-resize border-r-2 border-emerald-400"
                    />
                  </>
                )}
              </div>
            )}
            {(cropX.right > 0 || tool === 'sides') && (
              <div
                className="absolute top-0 right-0 h-full"
                style={{ width: `${cropX.right * 100}%`, ...BAND_STYLE }}
              >
                {cropX.right > 0 && (
                  <>
                    <span className="absolute top-0.5 right-1 bg-emerald-600 text-white text-[9px] font-bold px-1.5 py-0.5 rounded select-none">
                      CROPPED
                    </span>
                    <div
                      onPointerDown={(e) => dragCropEdge(e, 'right')}
                      className="absolute top-0 -left-2 w-4 h-full cursor-ew-resize border-l-2 border-emerald-400"
                    />
                  </>
                )}
              </div>
            )}

            {cuts.map((c, i) => (
              <div
                key={`cut-${i}`}
                onPointerDown={(e) => moveBand(e, i)}
                className="absolute left-0 w-full border-y-2 border-red-500 cursor-move"
                style={{ top: `${c.top * 100}%`, height: `${(c.bottom - c.top) * 100}%`, ...BAND_STYLE }}
              >
                <div
                  onPointerDown={(e) => dragBandEdge(e, i, 'top')}
                  className="absolute -top-1.5 left-0 w-full h-3 cursor-ns-resize"
                />
                <div
                  onPointerDown={(e) => dragBandEdge(e, i, 'bottom')}
                  className="absolute -bottom-1.5 left-0 w-full h-3 cursor-ns-resize"
                />
                <div className="absolute top-0.5 left-1 flex items-center space-x-1">
                  <span className="bg-red-600 text-white text-[9px] font-bold px-1.5 py-0.5 rounded select-none">
                    REMOVED
                  </span>
                  <button
                    type="button"
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={() => onChange({ cuts: cuts.filter((_, j) => j !== i), cropX, hideBoxes })}
                    className="bg-neutral-950/90 hover:bg-red-600 text-white rounded p-0.5"
                    title="Restore this part"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              </div>
            ))}

            {hideBoxes.map((b, i) => (
              <div
                key={`box-${i}`}
                onPointerDown={(e) => moveBox(e, i)}
                className="absolute border-2 border-amber-400 cursor-move"
                style={{
                  left: `${b.x * 100}%`,
                  top: `${b.y * 100}%`,
                  width: `${b.width * 100}%`,
                  height: `${b.height * 100}%`,
                  backgroundColor: BOX_FILL[b.mode],
                }}
              >
                <div className="absolute -top-5 left-0 flex items-center space-x-1">
                  <select
                    value={b.mode}
                    onPointerDown={(e) => e.stopPropagation()}
                    onChange={(e) => {
                      const mode = e.target.value as HideMode;
                      const boxes = hideBoxes.map((x, j) => (j === i ? { ...x, mode } : x));
                      onChange({ cuts, cropX, hideBoxes: boxes });
                      if (mode === 'fill' && !b.rows?.length) setBoxFillColors(i, boxes);
                    }}
                    className="bg-amber-600 text-white text-[9px] font-bold rounded px-1 py-0 focus:outline-none"
                  >
                    <option value="blur">BLUR</option>
                    <option value="black">BLACK</option>
                    <option value="white">WHITE</option>
                    <option value="fill">EDGE FILL</option>
                  </select>
                  <button
                    type="button"
                    onPointerDown={(e) => e.stopPropagation()}
                    onClick={() => onChange({ cuts, cropX, hideBoxes: hideBoxes.filter((_, j) => j !== i) })}
                    className="bg-neutral-950/90 hover:bg-red-600 text-white rounded p-0.5"
                    title="Remove hide box"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
                <div
                  onPointerDown={(e) => resizeBox(e, i)}
                  className="absolute -bottom-1.5 -right-1.5 w-3 h-3 bg-white border-2 border-amber-500 rounded-full cursor-nwse-resize"
                />
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between text-[11px] text-neutral-400">
        <span>
          Removed <strong className="text-red-300">{removedPct}%</strong> of page height
          {croppedPct > 0 && (
            <>
              {' '}• <strong className="text-emerald-300">{croppedPct}%</strong> of width
            </>
          )}{' '}
          • {cuts.length} cut(s) • {hideBoxes.length} hidden box(es)
          {(cropX.left > 0 || cropX.right > 0) && (
            <button
              type="button"
              onClick={() => onChange({ cuts, cropX: { left: 0, right: 0 }, hideBoxes })}
              className="ml-2 underline hover:text-red-300"
            >
              reset sides
            </button>
          )}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-1.5">
        <button
          type="button"
          onClick={handleAutoCut}
          disabled={detecting}
          className="col-span-2 px-2 py-1.5 bg-indigo-600 hover:bg-indigo-500 rounded-lg text-[11px] font-semibold text-white flex items-center justify-center space-x-1 disabled:opacity-50"
        >
          {detecting ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
          <span>Auto-cut Blank Gaps</span>
        </button>
        <button
          type="button"
          onClick={handleAutoSides}
          disabled={detecting}
          className="col-span-2 px-2 py-1.5 bg-emerald-700 hover:bg-emerald-600 rounded-lg text-[11px] font-semibold text-white flex items-center justify-center space-x-1 disabled:opacity-50"
        >
          {detecting ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
          <span>Auto-crop Blank Sides</span>
        </button>
        <button
          type="button"
          onClick={handleCoverSideStripes}
          disabled={detecting}
          className="col-span-2 px-2 py-1.5 bg-teal-700 hover:bg-teal-600 rounded-lg text-[11px] font-semibold text-white flex items-center justify-center space-x-1 disabled:opacity-50"
          title="Finds white/blank side stripes and paints over them with the scene's own edge colours"
        >
          {detecting ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
          <span>Cover Side Stripes (edge colour)</span>
        </button>
        <button
          type="button"
          onClick={() => onChange({ cuts: [], cropX, hideBoxes })}
          disabled={cuts.length === 0}
          className="px-2 py-1.5 bg-neutral-800 hover:bg-neutral-700 rounded-lg text-[11px] text-neutral-200 flex items-center justify-center space-x-1 disabled:opacity-40"
        >
          <Eraser className="w-3 h-3" />
          <span>Restore All Cuts</span>
        </button>
        <button
          type="button"
          onClick={() => onChange({ cuts, cropX, hideBoxes: [] })}
          disabled={hideBoxes.length === 0}
          className="px-2 py-1.5 bg-neutral-800 hover:bg-neutral-700 rounded-lg text-[11px] text-neutral-200 flex items-center justify-center space-x-1 disabled:opacity-40"
        >
          <Eraser className="w-3 h-3" />
          <span>Clear Hide Boxes</span>
        </button>
        {onRefitDuration && (
          <button
            type="button"
            onClick={onRefitDuration}
            className="col-span-2 px-2 py-1.5 bg-neutral-800 hover:bg-neutral-700 rounded-lg text-[11px] text-neutral-200 flex items-center justify-center space-x-1"
          >
            <Timer className="w-3 h-3" />
            <span>Re-fit Duration &amp; Scroll to Cleaned Page</span>
          </button>
        )}
      </div>

      <p className="text-[10px] text-neutral-500 leading-relaxed">
        <strong className="text-red-300">Cut Band</strong>: drag up/down on the page to remove a full-width strip (ads,
        credits, notes, empty space) — the rest closes up. <strong className="text-amber-300">Hide Box</strong>: drag a
        rectangle to blur or cover a watermark/logo. <strong className="text-emerald-300">Crop Sides</strong>: drag
        inward from the left/right edge to remove side parts (blank margins, neighbouring panels). Drag items to move,
        edges/corner to resize, ✕ to restore.
      </p>
    </div>
  );
}
