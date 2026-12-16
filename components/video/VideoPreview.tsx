'use client';

import React, {
  forwardRef,
  useCallback,
  useEffect,
  useRef,
  useState,
} from 'react';
import { Play, Pause, Maximize2 } from 'lucide-react';
import { FPS, FRAME_SIZE, type Aspect } from '@/lib/video/camera';
import { computeTimeline, sceneIndexAtFrame } from '@/lib/video/project';
import type { VideoScene } from '@/lib/video/project';
import { drawCompositionFrame } from '@/lib/video/canvasRender';

/**
 * Canvas player that replaces the Remotion Player — same frame-accurate model
 * (seekTo/getCurrentFrame + timeupdate/seeked/play/pause events) so the studio
 * wiring stays identical.
 */
export class PreviewPlayer extends EventTarget {
  frame = 0;
  durationInFrames = 1;
  playing = false;

  private emit(type: string, detail?: any) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }

  seekTo(f: number) {
    this.frame = Math.max(0, Math.min(this.durationInFrames - 1, Math.round(f)));
    this.emit('seeked', { frame: this.frame });
    this.emit('timeupdate', { frame: this.frame });
  }

  getCurrentFrame() {
    return this.frame;
  }

  play() {
    if (this.playing) return;
    if (this.frame >= this.durationInFrames - 1) this.frame = 0;
    this.playing = true;
    this.emit('play');
  }

  pause() {
    if (!this.playing) return;
    this.playing = false;
    this.emit('pause');
    this.emit('timeupdate', { frame: this.frame });
  }

  isPlaying() {
    return this.playing;
  }

  toggle() {
    this.playing ? this.pause() : this.play();
  }
}

interface Props {
  scenes: VideoScene[];
  aspect: Aspect;
  showSubtitles: boolean;
  player: PreviewPlayer;
  /** Background music — loops under the narration at `volume` (0-1). */
  bgm?: { url: string; volume: number };
  /** Pre-mixed master narration — when set, plays INSTEAD of per-scene audio. */
  masterAudioUrl?: string;
  style?: React.CSSProperties;
}

const VideoPreview = forwardRef<HTMLDivElement, Props>(function VideoPreview(
  { scenes, aspect, showSubtitles, player, bgm, masterAudioUrl, style },
  ref
) {
  const { width: FW, height: FH } = FRAME_SIZE[aspect];
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const imagesRef = useRef(new Map<string, HTMLImageElement>());
  const scratchRef = useRef({});
  const audioRef = useRef(new Map<string, HTMLAudioElement>());
  const rafRef = useRef(0);
  const lastTsRef = useRef(0);
  const propsRef = useRef({ scenes, aspect, showSubtitles });
  propsRef.current = { scenes, aspect, showSubtitles };
  const [playing, setPlaying] = useState(false);
  const [curFrame, setCurFrame] = useState(0);

  const { durationInFrames } = computeTimeline(scenes);
  player.durationInFrames = Math.max(1, durationInFrames);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    drawCompositionFrame(
      ctx,
      { scenes: propsRef.current.scenes, aspect: propsRef.current.aspect, showSubtitles: propsRef.current.showSubtitles },
      player.frame,
      imagesRef.current,
      scratchRef.current
    );
  }, [player]);

  /* Scene images — lazy load into the cache, redraw once ready */
  useEffect(() => {
    for (const s of scenes) {
      if (!imagesRef.current.has(s.src)) {
        const img = new Image();
        img.referrerPolicy = 'no-referrer';
        img.onload = draw;
        img.src = s.src;
        imagesRef.current.set(s.src, img);
      }
    }
    draw();
  }, [scenes, draw]);

  /* Scene audio elements — each voice is downloaded fully into a Blob first so
     it is instantly seekable (no range requests / buffering stalls). */
  const audioUrlRef = useRef(new Map<string, string>());
  const blobUrlsRef = useRef<string[]>([]);
  useEffect(() => {
    for (const s of scenes) {
      if (!s.audioUrl) continue;
      if (audioUrlRef.current.get(s.id) === s.audioUrl && audioRef.current.has(s.id)) continue;
      audioRef.current.get(s.id)?.pause(); // voice was regenerated — replace the old element
      const el = new Audio();
      el.preload = 'auto';
      audioRef.current.set(s.id, el);
      audioUrlRef.current.set(s.id, s.audioUrl);
      const url = s.audioUrl;
      fetch(url, { cache: 'reload' }) // bypass any stale copy of an old, broken WAV
        .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
        .then((blob) => {
          if (audioUrlRef.current.get(s.id) !== url) return;
          const obj = URL.createObjectURL(blob);
          blobUrlsRef.current.push(obj);
          el.src = obj;
        })
        .catch(() => {
          if (audioUrlRef.current.get(s.id) === url) el.src = url;
        });
    }
  }, [scenes]);

  /* Master narration — one element synced to the playhead, replaces per-scene audio */
  const masterRef = useRef<HTMLAudioElement | null>(null);
  const masterUrlRef = useRef<string>('');
  useEffect(() => {
    if (!masterAudioUrl) {
      masterRef.current?.pause();
      masterRef.current = null;
      masterUrlRef.current = '';
      return;
    }
    if (masterUrlRef.current !== masterAudioUrl) {
      masterRef.current?.pause();
      const el = new Audio(masterAudioUrl);
      el.preload = 'auto';
      masterRef.current = el;
      masterUrlRef.current = masterAudioUrl;
    }
  }, [masterAudioUrl]);

  /* Background music — one looping element synced to play/pause/seek */
  const bgmRef = useRef<HTMLAudioElement | null>(null);
  const bgmUrlRef = useRef<string>('');
  useEffect(() => {
    if (!bgm?.url) {
      bgmRef.current?.pause();
      bgmRef.current = null;
      bgmUrlRef.current = '';
      return;
    }
    if (bgmUrlRef.current !== bgm.url) {
      bgmRef.current?.pause();
      const el = new Audio(bgm.url);
      el.loop = true;
      el.preload = 'auto';
      bgmRef.current = el;
      bgmUrlRef.current = bgm.url;
    }
    if (bgmRef.current) bgmRef.current.volume = Math.max(0, Math.min(1, bgm.volume));
  }, [bgm?.url, bgm?.volume]);

  /* Keep scene audio aligned with the playhead */
  const syncAudio = useCallback(
    (frame: number) => {
      const { scenes: sc } = propsRef.current;
      const master = masterRef.current;
      if (master) {
        const sec = frame / FPS;
        const len = Number.isFinite(master.duration) ? master.duration : Infinity;
        const t = Math.min(sec, Math.max(0, len - 0.05));
        if (!player.playing || sec >= len - 0.03) {
          if (!master.paused) master.pause();
          if (Math.abs(master.currentTime - t) > 0.3) master.currentTime = t;
        } else if (master.paused && master.readyState >= 2) {
          master.currentTime = t;
          master.play().catch(() => {});
        } else if (!master.paused && Math.abs(master.currentTime - t) > 0.7) {
          master.currentTime = t;
        }
      }
      const bg = bgmRef.current;
      if (bg) {
        const sec = frame / FPS;
        const len = Number.isFinite(bg.duration) ? bg.duration : Infinity;
        const t = len === Infinity ? sec : sec % len;
        if (!player.playing) {
          if (!bg.paused) bg.pause();
          if (Math.abs(bg.currentTime - t) > 0.3) bg.currentTime = t;
        } else if (bg.paused && bg.readyState >= 2) {
          bg.currentTime = t;
          bg.play().catch(() => {});
        } else if (!bg.paused && Math.abs(bg.currentTime - t) > 0.7) {
          bg.currentTime = t; // re-sync only on real scrubs
        }
      }
      const { starts: st } = computeTimeline(sc);
      const idx = sceneIndexAtFrame(sc, st, frame);
      sc.forEach((s, i) => {
        const el = audioRef.current.get(s.id);
        if (masterRef.current) { if (el && !el.paused) el.pause(); return; } // master replaces per-scene voice
        if (!el) return;
        const localSec = (frame - st[i]) / FPS;
        const active = i === idx && player.playing && localSec >= 0 && localSec <= s.durationInFrames / FPS;
        if (!active) {
          if (!el.paused) el.pause();
          return;
        }
        if (el.readyState < 2 || el.seeking) return; // still loading - the playhead keeps going, voice joins when ready
        const len = Number.isFinite(el.duration) ? el.duration : Infinity;
        if (localSec >= len - 0.03) {
          // the voice is finished before its scene — never restart it
          if (!el.paused) el.pause();
          return;
        }
        const drift = Math.abs(el.currentTime - localSec);
        if (el.paused) {
          if (drift > 0.08) el.currentTime = localSec;
          el.play().catch(() => {});
        } else if (drift > 0.7) {
          el.currentTime = localSec; // only re-sync on a real jump (scrub), not every frame
        }
      });
    },
    [player]
  );

  /* Player events → local state + audio sync */
  useEffect(() => {
    const onTime = (e: Event) => {
      const f = (e as CustomEvent).detail.frame;
      setCurFrame(f);
      syncAudio(f);
      draw();
    };
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    player.addEventListener('timeupdate', onTime);
    player.addEventListener('seeked', onTime);
    player.addEventListener('play', onPlay);
    player.addEventListener('pause', onPause);
    return () => {
      player.removeEventListener('timeupdate', onTime);
      player.removeEventListener('seeked', onTime);
      player.removeEventListener('play', onPlay);
      player.removeEventListener('pause', onPause);
    };
  }, [player, syncAudio, draw]);

  /* Playback loop */
  useEffect(() => {
    if (!playing) return;
    let alive = true;
    lastTsRef.current = 0;
    const step = (ts: number) => {
      if (!alive || !player.playing) return;
      if (!lastTsRef.current) lastTsRef.current = ts;
      const dt = (ts - lastTsRef.current) / 1000;
      lastTsRef.current = ts;
      const next = player.frame + dt * FPS;
      if (next >= player.durationInFrames - 0.5) {
        player.frame = player.durationInFrames - 1;
        player.pause();
      } else {
        player.frame = Math.floor(next);
        player.dispatchEvent(new CustomEvent('timeupdate', { detail: { frame: player.frame } }));
      }
      rafRef.current = requestAnimationFrame(step);
    };
    rafRef.current = requestAnimationFrame(step);
    return () => {
      alive = false;
      cancelAnimationFrame(rafRef.current);
    };
  }, [playing, player]);

  /* Pause audio + player on unmount */
  useEffect(
    () => () => {
      cancelAnimationFrame(rafRef.current);
      audioRef.current.forEach((el) => el.pause());
      bgmRef.current?.pause();
      masterRef.current?.pause();
      blobUrlsRef.current.forEach((u) => URL.revokeObjectURL(u));
      blobUrlsRef.current = [];
    },
    []
  );

  const fmt = (f: number) => `${(f / FPS).toFixed(1)}s`;

  return (
    <div ref={ref} className="absolute inset-0 flex flex-col bg-black" style={style}>
      <div ref={boxRef} className="relative flex-1 min-h-0">
        <canvas
          ref={canvasRef}
          width={FW}
          height={FH}
          className="absolute inset-0 w-full h-full cursor-pointer"
          onClick={() => player.toggle()}
          onDoubleClick={() => boxRef.current?.requestFullscreen?.()}
        />
      </div>
      {/* Minimal player controls */}
      <div className="flex items-center space-x-2 bg-neutral-950/95 px-3 py-1.5 select-none">
        <button
          type="button"
          onClick={() => player.toggle()}
          className="text-white hover:text-indigo-400 transition-colors"
        >
          {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
        </button>
        <input
          type="range"
          min={0}
          max={Math.max(1, durationInFrames - 1)}
          value={curFrame}
          onChange={(e) => player.seekTo(Number(e.target.value))}
          className="flex-1 h-1 accent-indigo-500 cursor-pointer"
        />
        <span className="text-[10px] text-neutral-400 font-mono whitespace-nowrap">
          {fmt(curFrame)} / {fmt(durationInFrames)}
        </span>
        <button
          type="button"
          onClick={() => boxRef.current?.requestFullscreen?.()}
          className="text-neutral-400 hover:text-white transition-colors"
        >
          <Maximize2 className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
});

export default VideoPreview;
