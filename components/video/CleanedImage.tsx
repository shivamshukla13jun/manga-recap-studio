import React from 'react';
import type { CropX, HideBox, Segment } from '@/lib/video/cleanup';

type ImgRenderer = (style: React.CSSProperties, key?: string) => React.ReactNode;

interface Props {
  /** Kept slices of the original image (from keptSegments). */
  segments: Segment[];
  /** Left/right crop (fractions of ORIGINAL width). */
  cropX?: CropX;
  hideBoxes: HideBox[];
  renderImg: ImgRenderer;
  /** Blur radius for hide boxes, in px of the rendered image. */
  blurPx: number;
  imageFilter?: string;
}

/**
 * Lays out the cleaned image inside a parent box that already has the cleaned
 * aspect ratio. Everything is in percentages so the same markup works in the
 * Remotion composition (px-sized parent) and in the editor (responsive parent).
 */
export default function CleanedImage({ segments, cropX, hideBoxes, renderImg, blurPx, imageFilter }: Props) {
  const kept = segments.reduce((s, seg) => s + seg.end - seg.start, 0) || 1;
  // Left/right crop: the rendered image is offset so only the kept x-range shows.
  const cropL = cropX?.left || 0;
  const cropW = Math.max(0.01, 1 - cropL - (cropX?.right || 0));
  const imgLeft = `${(-cropL / cropW) * 100}%`;
  const imgWidth = `${100 / cropW}%`;
  const boxX = (x: number) => (x - cropL) / cropW;
  const boxW = (w: number) => w / cropW;

  return (
    <>
      {segments.map((seg) => {
        const segH = seg.end - seg.start;
        return (
          <div
            key={`${seg.start}-${seg.end}`}
            style={{
              position: 'absolute',
              left: 0,
              width: '100%',
              top: `${(seg.offset / kept) * 100}%`,
              height: `${(segH / kept) * 100}%`,
              overflow: 'hidden',
            }}
          >
            {renderImg({
              position: 'absolute',
              left: imgLeft,
              width: imgWidth,
              top: `${(-seg.start / segH) * 100}%`,
              height: `${100 / segH}%`,
              maxWidth: 'none',
              filter: imageFilter,
            })}

            {hideBoxes
              .filter((b) => b.y < seg.end && b.y + b.height > seg.start && b.x + b.width > cropL && b.x < cropL + cropW)
              .map((b, i) => (
                <div
                  key={i}
                  style={{
                    position: 'absolute',
                    left: `${boxX(b.x) * 100}%`,
                    width: `${boxW(b.width) * 100}%`,
                    top: `${((b.y - seg.start) / segH) * 100}%`,
                    height: `${(b.height / segH) * 100}%`,
                    overflow: 'hidden',
                    backgroundColor: b.mode === 'black' ? '#000' : b.mode === 'white' ? '#fff' : undefined,
                    borderRadius: b.mode === 'fill' && b.shape !== 'rect' ? '45%' : undefined,
                  }}
                >
                  {b.mode === 'fill' &&
                    (b.rows && b.rows.length ? b.rows : [`${b.color || '#fff'}|${b.color || '#fff'}`]).map((row, ri, all) => {
                      const [l, rr] = row.split('|');
                      return (
                        <div
                          key={ri}
                          style={{
                            position: 'absolute',
                            left: 0,
                            right: 0,
                            top: `${(ri / all.length) * 100}%`,
                            height: `${100 / all.length + 0.5}%`,
                            background: `linear-gradient(90deg, ${l}, ${rr || l})`,
                          }}
                        />
                      );
                    })}
                  {b.mode === 'blur' &&
                    renderImg({
                      position: 'absolute',
                      left: `${(-boxX(b.x) / boxW(b.width)) * 100}%`,
                      width: `${100 / boxW(b.width)}%`,
                      top: `${(-b.y / b.height) * 100}%`,
                      height: `${100 / b.height}%`,
                      maxWidth: 'none',
                      filter: `blur(${blurPx}px)`,
                    })}
                </div>
              ))}
          </div>
        );
      })}
    </>
  );
}
