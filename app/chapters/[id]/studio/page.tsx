'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState, use } from 'react';
import Link from 'next/link';
import VideoPreview, { PreviewPlayer } from '@/components/video/VideoPreview';
import Navbar from '@/components/Navbar';
import MultiPlatformPublishPanel from '@/components/MultiPlatformPublishPanel';
import CameraEditor from '@/components/video/CameraEditor';
import {
  Aspect,
  CameraPreset,
  FPS,
  FRAME_SIZE,
  defaultCamera,
  defaultDurationSeconds,
  interpolateCamera,
  presetCamera,
  splitCamera,
} from '@/lib/video/camera';
import {
  buildVideoProps,
  computeTimeline,
  effectiveImageHeight,
  effectiveImageWidth,
  loadImageSize,
  sceneCamera,
  sceneIndexAtFrame,
  toVideoSrc,
  TRANSITION_OPTIONS,
} from '@/lib/video/project';
import { detectBlankGaps, detectBlankSides, detectSceneSegments, keptFraction, keptSegments, keptXFraction, normalizeCropX, normalizeCuts, normalizeHideBoxes } from '@/lib/video/cleanup';
import { fillGaps, splitStoryForSegments } from '@/lib/storySplit';
import { MIN_WORDS_PER_SCENE, countWords, narrationSeconds } from '@/lib/video/pacing';
import { detectBubbleCleanup, type BubbleCleanup } from '@/lib/video/bubbles';
import SceneCleanupEditor from '@/components/video/SceneCleanupEditor';
import { renderVideoToBlob } from '@/lib/video/exportVideo';
import { moodPickFor } from '@/lib/video/moodFx';
import {
  Film,
  Plus,
  Trash2,
  Sparkles,
  Upload,
  ArrowLeft,
  Loader2,
  Volume2,
  Mic,
  Check,
  CheckSquare,
  Square,
  Layers,
  Eye,
  EyeOff,
  Globe,
  Scissors,
  ChevronUp,
  ChevronDown,
  Smartphone,
  Monitor,
  Video,
  Timer,
  Eraser,
  Languages,
  RefreshCw,
  Save,
  Download,
  ToggleLeft,
  ToggleRight,
  Wand2,
  BookOpen,
  Music,
} from 'lucide-react';

export const dynamic = 'force-dynamic';

const pageImage = (page: any) => page.editedUrl || page.originalUrl;

const cleanScene = (s: any) => ({
  ...s,
  narration: s.narration?.startsWith('Narration for Page') ? '' : s.narration || '',
  visualEffect: s.visualEffect || 'none',
});

/** One-click look presets: camera move + camera FX + visual FX + transition. */
const STYLE_PRESETS: {
  id: string;
  label: string;
  camera: CameraPreset;
  effects: string;
  visual: string;
  transition: string;
}[] = [
  { id: 'recap', label: 'Recap', camera: 'read-down', effects: 'none', visual: 'none', transition: 'push-cut' },
  { id: 'cinematic', label: 'Cinematic', camera: 'dolly-in', effects: 'breathe', visual: 'letterbox', transition: 'dissolve' },
  { id: 'action', label: 'Action', camera: 'whip-pan', effects: 'shake', visual: 'speed-lines', transition: 'blur-slide' },
  { id: 'dramatic', label: 'Dramatic', camera: 'focus-pull', effects: 'heartbeat', visual: 'noir', transition: 'fade' },
  { id: 'dreamy', label: 'Dreamy', camera: 'drift', effects: 'float', visual: 'bloom', transition: 'cross-zoom' },
  { id: 'slides', label: 'Slideshow', camera: 'full-page', effects: 'none', visual: 'vignette', transition: 'fade' },
];

export default function VideoStudioPage({ params }: { params: Promise<{ id: string }> }) {
  const resolvedParams = use(params);
  const chapterId = resolvedParams.id;

  const [chapter, setChapter] = useState<any>(null);
  const [scenes, setScenes] = useState<any[]>([]);
  const [pages, setPages] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeSceneId, setActiveSceneId] = useState<string | null>(null);

  // Page splitter / insert / reorder states
  const [addingPage, setAddingPage] = useState(false);
  const [lastStylePreset, setLastStylePreset] = useState<string>('');
  const pageFileInputRef = useRef<HTMLInputElement | null>(null);
  const insertOrderRef = useRef<number>(0);

  // Checkbox Selection States
  const [selectedPageIds, setSelectedPageIds] = useState<string[]>([]);
  const [selectedSceneIds, setSelectedSceneIds] = useState<string[]>([]);
  const [batchAdding, setBatchAdding] = useState(false);
  const [addProgress, setAddProgress] = useState('');
  const [batchDeleting, setBatchDeleting] = useState(false);

  // Auto-save toggle (off by default)
  const [autoSave, setAutoSave] = useState(() => {
    if (typeof window !== 'undefined') return localStorage.getItem('studio-auto-save') === 'true';
    return false;
  });
  // Transition applied automatically to every newly-added scene
  const [defaultTransition, setDefaultTransition] = useState(() =>
    typeof window !== 'undefined' ? localStorage.getItem('studio-default-transition') || 'fade' : 'fade'
  );
  const changeDefaultTransition = (t: string) => {
    setDefaultTransition(t);
    localStorage.setItem('studio-default-transition', t);
  };
  // Status & Audio States
  const [saveStatus, setSaveStatus] = useState<'saved' | 'saving' | 'unsaved'>('saved');
  const [lastSaved, setLastSaved] = useState<string>('Just now');
  const [uploadingAudio, setUploadingAudio] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);

  // Hindi translation states (page text comes from PDF uploads — no OCR engine)
  const [translatingAll, setTranslatingAll] = useState(false);
  const [ocrSuccessMessage, setOcrSuccessMessage] = useState('');
  const [canTranslate, setCanTranslate] = useState(false);
  const [translating, setTranslating] = useState(false);

  // AI story (Ollama/Gemini) + Kokoro voice generation
  const [generatingStory, setGeneratingStory] = useState(false);
  const [storingPdf, setStoringPdf] = useState(false);
  const pdfDocInputRef = useRef<HTMLInputElement | null>(null);
  const [generatingVoice, setGeneratingVoice] = useState(false);
  const [aiGenProgress, setAiGenProgress] = useState<{ done: number; total: number } | null>(null);
  const [aiGenMessage, setAiGenMessage] = useState('');
  const [kokoroAvailable, setKokoroAvailable] = useState(false);
  const [kokoroVoices, setKokoroVoices] = useState<{ id: string; label: string }[]>([]);
  const [ttsLang, setTtsLang] = useState<'en' | 'hi'>(() =>
    typeof window !== 'undefined' ? (localStorage.getItem('studio-tts-lang') as 'en' | 'hi') || 'hi' : 'hi'
  );
  const [ttsVoice, setTtsVoice] = useState(() =>
    typeof window !== 'undefined' ? localStorage.getItem('studio-tts-voice') || '' : ''
  );
  // Split tall pages at panel gaps into per-panel scenes when adding to video
  const [detectScenes, setDetectScenes] = useState(() =>
    typeof window !== 'undefined' ? localStorage.getItem('studio-detect-scenes') !== 'off' : true
  );
  // Mask speech bubbles in the video (the narrator speaks instead)
  const [hideBubbles, setHideBubbles] = useState(() =>
    typeof window !== 'undefined' ? localStorage.getItem('studio-hide-bubbles') !== 'off' : true
  );
  const [bubbleProgress, setBubbleProgress] = useState(false);

  // YouTube Publish Panel
  const [showPublishPanel, setShowPublishPanel] = useState(false);
  // MP4 export (renders + downloads straight from the studio)
  // Chapter story editor (fix the AI's mistakes before adding pages to the video)
  const [storyEditorOpen, setStoryEditorOpen] = useState(false);
  const [storyDrafts, setStoryDrafts] = useState<Record<string, string>>({});
  const [recapDraft, setRecapDraft] = useState('');
  const [applyStoryToScenes, setApplyStoryToScenes] = useState(true);
  const [savingStory, setSavingStory] = useState(false);
  const [showExportPreview, setShowExportPreview] = useState(false);
  const [exportPlayer] = useState(() => new PreviewPlayer());
  const [exporting, setExporting] = useState(false);
  const [exportLabel, setExportLabel] = useState('');
  const exportAbortRef = useRef<AbortController | null>(null);

  // Server-side FFmpeg render state
  const [rendering, setRendering] = useState(false);
  const [renderProgress, setRenderProgress] = useState(0);
  const [renderStatus, setRenderStatus] = useState<'idle' | 'rendering' | 'done' | 'error'>('idle');
  const [renderVideoUrl, setRenderVideoUrl] = useState<string | null>(null);
  const [renderError, setRenderError] = useState('');

  // In-place audio cleanup state
  const [audioCleanMsg, setAudioCleanMsg] = useState('');

  // Video output & player state
  const [aspect, setAspect] = useState<Aspect>('16:9');
  const [showSubtitles, setShowSubtitles] = useState(false);
  /** Global background music — ONE track for every series/chapter (Setting doc 'bgm'). */
  const bgmInputRef = useRef<HTMLInputElement>(null);
  const [bgmCfg, setBgmCfg] = useState<{ url: string; fileName?: string; volume: number } | null>(null);
  const [bgmUploading, setBgmUploading] = useState(false);
  const [playheadFrame, setPlayheadFrame] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [splitting, setSplitting] = useState(false);
  const [pxPerSecond, setPxPerSecond] = useState(14);
  const [inspectorTab, setInspectorTab] = useState<'camera' | 'remove'>('camera');
  const [autoCutProgress, setAutoCutProgress] = useState<{ done: number; total: number } | null>(null);
  const [player] = useState(() => new PreviewPlayer());

  // Debounced per-scene saves (camera dragging / typing fire many updates)
  const saveTimers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const pendingPatches = useRef<Record<string, any>>({});
  const measuringRef = useRef(new Set<string>());

  useEffect(() => {
    const saved = localStorage.getItem(`studio-aspect-${chapterId}`);
    if (saved === '16:9' || saved === '9:16') {
      const t = setTimeout(() => setAspect(saved), 0);
      return () => clearTimeout(t);
    }
  }, [chapterId]);



  // Whether an AI provider is configured for EN→HI translation
  useEffect(() => {
    fetch('/api/ocr-providers')
      .then((r) => r.json())
      .then((d) => {
        if (!d.success) return;
        setCanTranslate(Boolean(d.canTranslate));
      })
      .catch(() => {});
  }, []);

  // Kokoro voices for the TTS picker (empty when the container isn't running)
  useEffect(() => {
    fetch('/api/tts/voices')
      .then((r) => r.json())
      .then((d) => {
        if (!d.success) return;
        setKokoroAvailable(Boolean(d.data.available));
        setKokoroVoices(d.data.voices || []);
      })
      .catch(() => {});
  }, []);

  const changeAspect = (a: Aspect) => {
    setAspect(a);
    localStorage.setItem(`studio-aspect-${chapterId}`, a);
  };

  useEffect(() => {
    async function loadStudioData() {
      try {
        const [chapRes, pagesRes, scenesRes] = await Promise.all([
          fetch(`/api/chapters/${chapterId}`),
          fetch(`/api/chapters/${chapterId}/pages`),
          fetch(`/api/scenes?chapterId=${chapterId}`),
        ]);
        fetch('/api/settings/bgm').then((r) => r.json()).then((d) => {
          if (d.success) setBgmCfg(d.data.bgm);
        }).catch(() => {});
        const cData = await chapRes.json();
        const pData = await pagesRes.json();
        const sData = await scenesRes.json();

        if (cData.success) setChapter(cData.data);
        if (pData.success) setPages(pData.data);
        if (sData.success) {
          // Clean out legacy "Narration for Page..." placeholders from previous versions
          const cleanedScenes = sData.data.map(cleanScene);
          setScenes(cleanedScenes);
          if (cleanedScenes.length > 0) setActiveSceneId(cleanedScenes[0]._id);
        }
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    }
    loadStudioData();
  }, [chapterId]);

  // Older scenes have no stored image size — measure once and persist it
  useEffect(() => {
    const missing = scenes.filter(
      (s) => s.image && !(s.imageWidth && s.imageHeight) && !measuringRef.current.has(s._id)
    );
    if (missing.length === 0) return;
    missing.forEach((s) => measuringRef.current.add(s._id));
    (async () => {
      for (const s of missing) {
        try {
          const { width, height } = await loadImageSize(s.image);
          setScenes((prev) => prev.map((p) => (p._id === s._id ? { ...p, imageWidth: width, imageHeight: height } : p)));
          fetch(`/api/scenes/${s._id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ imageWidth: width, imageHeight: height }),
          }).catch(() => {});
        } catch (e) {
          console.warn(e);
        }
      }
    })();
  }, [scenes]);

  const videoProps = useMemo(() => ({
    ...buildVideoProps(scenes, aspect, showSubtitles),
    bgm: bgmCfg?.url ? { url: bgmCfg.url, volume: bgmCfg.volume ?? 0.15 } : undefined,
    masterAudioUrl: chapter?.masterAudio?.url || undefined,
  }), [scenes, aspect, showSubtitles, bgmCfg?.url, bgmCfg?.volume, chapter?.masterAudio?.url]);
  const timeline = useMemo(() => computeTimeline(videoProps.scenes), [videoProps.scenes]);
  const frameSize = FRAME_SIZE[aspect];

  const playheadSceneIdx = videoProps.scenes.length
    ? sceneIndexAtFrame(videoProps.scenes, timeline.starts, playheadFrame)
    : -1;
  const playheadSceneId = playheadSceneIdx >= 0 ? videoProps.scenes[playheadSceneIdx].id : null;

  // Player → studio sync (throttled by the player's timeupdate cadence)
  useEffect(() => {
    if (!player) return;
    const onTime = (e: Event) => setPlayheadFrame((e as CustomEvent).detail.frame);
    const onPlay = () => setIsPlaying(true);
    const onPause = () => {
      setIsPlaying(false);
      setPlayheadFrame(player.getCurrentFrame());
    };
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
  }, [loading, player]);

  // While playing, the inspector follows the scene under the playhead
  const followedSceneId = isPlaying && playheadSceneId ? playheadSceneId : activeSceneId;
  const activeScene = scenes.find((s) => s._id === followedSceneId) || null;

  const seekToScene = (sceneId: string) => {
    setActiveSceneId(sceneId);
    const idx = videoProps.scenes.findIndex((s) => s.id === sceneId);
    if (idx >= 0) {
      player.seekTo(timeline.starts[idx]);
      setPlayheadFrame(timeline.starts[idx]);
    }
  };

  const nextOrder = (offset = 0) => scenes.reduce((m, s) => Math.max(m, s.order || 0), 0) + 1 + offset;

  const markSaved = () => {
    setSaveStatus('saved');
    setLastSaved(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
  };

  const autoSaveRef = useRef(autoSave);
  useEffect(() => { autoSaveRef.current = autoSave; }, [autoSave]);

  const flushScene = useCallback(async (sceneId: string) => {
    const body = pendingPatches.current[sceneId];
    if (!body) return;
    delete pendingPatches.current[sceneId];
    setSaveStatus('saving');
    try {
      const res = await fetch(`/api/scenes/${sceneId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error('save failed');
      markSaved();
    } catch {
      setSaveStatus('unsaved');
    }
  }, []);

  const patchScene = useCallback((sceneId: string, patch: Record<string, any>) => {
    setScenes((prev) => prev.map((s) => (s._id === sceneId ? { ...s, ...patch } : s)));
    pendingPatches.current[sceneId] = { ...(pendingPatches.current[sceneId] || {}), ...patch };
    setSaveStatus('unsaved');
    clearTimeout(saveTimers.current[sceneId]);
    if (autoSaveRef.current) {
      saveTimers.current[sceneId] = setTimeout(() => flushScene(sceneId), 450);
    }
  }, [flushScene]);

  const saveAllPending = useCallback(async () => {
    const ids = Object.keys(pendingPatches.current);
    if (ids.length === 0) return;
    await Promise.all(ids.map((id) => flushScene(id)));
  }, [flushScene]);

  const toggleAutoSave = () => {
    const next = !autoSave;
    setAutoSave(next);
    localStorage.setItem('studio-auto-save', String(next));
    if (next) {
      // Flush any pending changes immediately
      Object.keys(pendingPatches.current).forEach((id) => flushScene(id));
    }
  };

  const handleUpdateActiveScene = (field: string, value: any) => {
    if (activeScene) patchScene(activeScene._id, { [field]: value });
  };

  /** Apply a camera preset to every scene, computed per-page from its own image size. */
  const applyPresetToAllScenes = (preset: CameraPreset) => {
    scenes.forEach((s) => {
      if (!s.imageWidth || !s.imageHeight) return;
      patchScene(s._id, {
        camera: presetCamera(preset, aspect, effectiveImageWidth(s), effectiveImageHeight(s), s.camera),
      });
    });
  };

  /** Detect blank gaps + blank side margins on every page and cut/crop them,
      then re-fit camera + duration. */
  const autoCutBlankGapsAll = async (list?: any[], silent?: boolean) => {
    const targets = (list || scenes).filter((s) => s.image && s.imageWidth && s.imageHeight);
    if (targets.length === 0 || autoCutProgress) return;
    setAutoCutProgress({ done: 0, total: targets.length });
    let found = 0;
    for (const s of targets) {
      try {
        const gaps = await detectBlankGaps(toVideoSrc(s.image), s.imageWidth, s.imageHeight);
        const sides = await detectBlankSides(toVideoSrc(s.image), s.imageWidth, s.imageHeight);
        const cuts = gaps.length ? normalizeCuts([...(s.cuts || []), ...gaps]) : s.cuts;
        const cropX = sides.left || sides.right
          ? normalizeCropX({ left: Math.max(s.cropX?.left || 0, sides.left), right: Math.max(s.cropX?.right || 0, sides.right) })
          : s.cropX;
        if (gaps.length || sides.left || sides.right) {
          found++;
          const next = { ...s, cuts, cropX };
          const effH = s.imageHeight * keptFraction(cuts);
          patchScene(s._id, {
            cuts,
            cropX,
            duration: defaultDurationSeconds(aspect, effectiveImageWidth(next), effH),
            camera: defaultCamera(aspect, effectiveImageWidth(next), effH),
          });
        }
      } catch {
        // Skip pages whose image can't be loaded for analysis
      }
      setAutoCutProgress((p) => (p ? { ...p, done: p.done + 1 } : p));
    }
    setAutoCutProgress(null);
    if (found === 0 && !silent) alert('No large blank gaps or side margins found on any page.');
  };

  /** Apply a single field (duration / transition / effects / visualEffect) to every scene. */
  const applyFieldToAllScenes = (field: string, value: any) => {
    scenes.forEach((s) => patchScene(s._id, { [field]: value }));
  };

  /** Detect each scene's mood from its narration and auto-assign fitting
      camera motion + visual FX + transition (action→shake/speed-lines,
      sad→rain, mystery→vignette, heroic→bloom, dramatic→letterbox). */
  const handleAutoFx = () => {
    if (!scenes.length) return;
    const counts: Record<string, number> = {};
    scenes.forEach((s) => {
      const pick = moodPickFor(`${s.narrationHi || ''} ${s.narration || ''}`);
      counts[pick.mood] = (counts[pick.mood] || 0) + 1;
      patchScene(s._id, {
        effects: pick.effects,
        visualEffect: pick.visualEffect,
        transition: pick.transition,
        camera: presetCamera(pick.camera, aspect, effectiveImageWidth(s), effectiveImageHeight(s)),
      });
    });
    setAudioCleanMsg(
      `Auto FX by mood — ${Object.entries(counts).map(([m, n]) => `${m} ×${n}`).join(', ')}`
    );
    setTimeout(() => setAudioCleanMsg(''), 8000);
  };

  /** Tiny "apply to all scenes" button placed next to inspector field labels. */
  const applyAllBtn = (field: string, value: any) => (
    <button
      type="button"
      onClick={() => applyFieldToAllScenes(field, value)}
      className="ml-1.5 text-neutral-500 hover:text-indigo-400 transition-colors align-middle"
      title={`Apply this to all ${scenes.length} scenes`}
    >
      <Layers className="w-3 h-3 inline" />
    </button>
  );

  // Refresh pages + scenes after a background job completes
  const refreshOcrResults = async () => {
    const pRes = await fetch(`/api/chapters/${chapterId}/pages`);
    const pData = await pRes.json();
    if (pData.success) setPages(pData.data);

    const sRes = await fetch(`/api/scenes?chapterId=${chapterId}`);
    const sData = await sRes.json();
    const freshScenes = sData.success ? sData.data.map(cleanScene) : [];
    if (sData.success) setScenes(freshScenes);
    return { freshPages: pData.success ? pData.data : [], freshScenes };
  };

  const handleTranslateToHindi = async () => {
    if (!activeScene?.narration?.trim()) return;
    const sceneId = activeScene._id;
    setTranslating(true);
    try {
      const res = await fetch('/api/translate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: activeScene.narration, target: 'hi' }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Translation failed');
      patchScene(sceneId, { narrationHi: data.data.text });
    } catch (e: any) {
      alert(e.message || 'Translation failed');
    } finally {
      setTranslating(false);
    }
  };

  /* ---------- AI story (Ollama/Gemini) + Kokoro voice generation ---------- */

  const changeTtsLang = (l: 'en' | 'hi') => {
    setTtsLang(l);
    localStorage.setItem('studio-tts-lang', l);
  };
  const changeTtsVoice = (v: string) => {
    setTtsVoice(v);
    localStorage.setItem('studio-tts-voice', v);
  };

  const generateStoryForScene = async (scene: any) => {
    const res = await fetch(`/api/scenes/${scene._id}/story`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await res.json();
    if (!data.success) throw new Error(data.error || 'Story generation failed');
    patchScene(scene._id, { narrationHi: data.data.narrationHi, duration: narrationSeconds(data.data.narrationHi) });
  };

  const callAlign = async (scene: any, mode: 'see' | 'write') => {
    const res = await fetch(`/api/scenes/${scene._id}/story`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ align: mode }),
    });
    const data = await res.json();
    if (!data.success) throw new Error(data.error || 'Scene alignment failed');
    patchScene(
      scene._id,
      mode === 'see'
        ? { dialogue: data.data.dialogue }
        : { narrationHi: data.data.narrationHi, duration: narrationSeconds(data.data.narrationHi) }
    );
  };

  /**
   * Match narration to what each scene really shows/says. Two passes so each
   * Ollama model loads only once: 1) a vision model reads every scene,
   * 2) the text model writes each scene's narration from what was read.
   */
  const alignScenes = async (targets: any[]) => {
    const ordered = [...targets].sort((a, b) => (a.order || 0) - (b.order || 0));
    if (!ordered.length) return;
    genErrorRef.current = '';
    setAiGenMessage(`Step 1/2: reading what each of ${ordered.length} scenes shows…`);
    const read = new Set<string>();
    await runForScenes(ordered, async (s) => {
      await callAlign(s, 'see');
      read.add(s._id);
    });
    const toWrite = ordered.filter((s) => read.has(s._id));
    setAiGenMessage(`Step 2/2: writing narration for ${toWrite.length} scenes…`);
    const done = await runForScenes(toWrite, (s) => callAlign(s, 'write'));
    // names are only remembered once they appear in the text the scenes revealed
    if (read.size) fetch(`/api/chapters/${chapterId}/memory`, { method: 'POST' }).catch(() => {});
    setAiGenMessage(
      `Narration matched to what each scene shows for ${done}/${ordered.length} scenes` +
        (done < ordered.length
          ? ` — the rest keep the page-story text${genErrorRef.current ? ` (${genErrorRef.current})` : ''}`
          : '')
    );
    setTimeout(() => setAiGenMessage(''), 12000);
  };

  const openStoryEditor = () => {
    const drafts: Record<string, string> = {};
    pages.forEach((p) => (drafts[p._id] = p.aiStory || ''));
    setStoryDrafts(drafts);
    setRecapDraft(chapter?.recap || '');
    setApplyStoryToScenes(scenes.length > 0);
    setStoryEditorOpen(true);
  };

  const saveStoryEdits = async () => {
    setSavingStory(true);
    try {
      let changed = 0;
      for (const p of pages) {
        const draft = (storyDrafts[p._id] ?? p.aiStory ?? '').trim();
        if (draft === (p.aiStory || '').trim()) continue;
        const res = await fetch(`/api/chapters/${chapterId}/pages/${p._id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ aiStory: draft, applyToScenes: applyStoryToScenes }),
        });
        const d = await res.json();
        if (!d.success) throw new Error(d.error || 'Saving the story failed');
        changed++;
      }
      if (recapDraft.trim() !== (chapter?.recap || '').trim()) {
        const res = await fetch(`/api/chapters/${chapterId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ recap: recapDraft }),
        });
        const d = await res.json();
        if (!d.success) throw new Error(d.error || 'Saving the recap failed');
        setChapter((prev: any) => ({ ...prev, recap: recapDraft.trim() }));
      }
      await refreshOcrResults();
      if (changed) fetch(`/api/chapters/${chapterId}/memory`, { method: 'POST' }).catch(() => {});
      setStoryEditorOpen(false);
      setAiGenMessage(
        changed ? `Story saved — ${changed} page(s) corrected${applyStoryToScenes && scenes.length ? ', scenes updated' : ''}` : 'Story saved'
      );
      setTimeout(() => setAiGenMessage(''), 7000);
    } catch (e: any) {
      alert(e.message || 'Saving the story failed');
    } finally {
      setSavingStory(false);
    }
  };

  /**
   * No AI: give every scene narration (empty ones get their share of the page
   * story) and set each scene's duration to the time a normal narrator needs
   * to say its text.
   */
  const fitTextAndDurations = () => {
    let filled = 0;
    let timed = 0;
    let stillEmpty = 0;
    const byPage = new Map<string, any[]>();
    scenes.forEach((s) => byPage.set(s.pageId || '', [...(byPage.get(s.pageId || '') || []), s]));
    byPage.forEach((group, pageId) => {
      const page = pages.find((p) => p._id === pageId);
      const ordered = [...group].sort((a, b) => (a.order || 0) - (b.order || 0));
      const story = page?.aiStory || page?.extractedTextHi || '';
      const parts = story.trim()
        ? splitStoryForSegments(story, ordered.map((s) => keptFraction(s.cuts) || 1))
        : [];
      // 1) empty scene -> its share of the page story; 2) still empty -> half of the nearest scene's text
      const current = ordered.map((s, i) => (s.narrationHi || '').trim() || (parts[i] || '').trim());
      const texts = fillGaps(current);
      ordered.forEach((s, i) => {
        const text = texts[i];
        const had = (s.narrationHi || '').trim();
        if (!text) {
          stillEmpty++;
          return;
        }
        const patch: Record<string, any> = { duration: narrationSeconds(text) };
        if (text !== had) {
          patch.narrationHi = text;
          if (!had) filled++;
        }
        patchScene(s._id, patch);
        timed++;
      });
    });
    setAiGenMessage(
      `Narration filled for ${filled} empty scenes (no AI); ${timed} scene durations set from word count` +
        (stillEmpty ? ` — ${stillEmpty} scene(s) have no text to share (page story too short)` : '') +
        ' — press Save to keep it'
    );
    setTimeout(() => setAiGenMessage(''), 10000);
  };

  /** Remove speech bubbles (+ the white space around them) on every scene. */
  const hideBubblesOnScenes = async (targets: any[]) => {
    if (!targets.length || bubbleProgress) return;
    setBubbleProgress(true);
    const cache = new Map<string, BubbleCleanup>();
    let changed = 0;
    try {
      for (const s of targets) {
        if (!s.image || !s.imageWidth || !s.imageHeight) continue;
        let cl = cache.get(s.image);
        if (!cl) {
          try {
            cl = await detectBubbleCleanup(toVideoSrc(s.image), s.imageWidth, s.imageHeight);
          } catch {
            cl = { hideBoxes: [], cuts: [] };
          }
          cache.set(s.image, cl);
        }
        const manual = (s.hideBoxes || []).filter((b: any) => b.mode !== 'fill');
        const segs = keptSegments(s.cuts);
        const sourceRange =
          s.sourceRange || (segs.length ? { top: segs[0].start, bottom: segs[segs.length - 1].end } : { top: 0, bottom: 1 });
        const merged = normalizeCuts([...(s.cuts || []), ...cl.cuts]);
        const patch: Record<string, any> = { hideBoxes: [...manual, ...cl.hideBoxes], sourceRange };
        // normalizeCuts() returns [] when everything would be cut - keep the old cuts then
        if (merged.length) {
          const effH = s.imageHeight * keptFraction(merged);
          Object.assign(patch, {
            cuts: merged,
            camera: defaultCamera(aspect, effectiveImageWidth(s), effH),
          });
        }
        patchScene(s._id, patch);
        if (cl.hideBoxes.length || cl.cuts.length) changed++;
      }
      setAiGenMessage(`Speech bubbles removed in ${changed}/${targets.length} scenes — press Save to keep it`);
      setTimeout(() => setAiGenMessage(''), 8000);
    } finally {
      setBubbleProgress(false);
    }
  };

  const generateVoiceForScene = async (scene: any) => {
    const res = await fetch(`/api/scenes/${scene._id}/tts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lang: ttsLang, voice: ttsVoice || undefined }),
    });
    const data = await res.json();
    if (!data.success) throw new Error(data.error || 'Voice generation failed');
    patchScene(scene._id, { audio: data.data.audio, duration: data.data.duration });
  };

  const handleGenerateStory = async () => {
    if (!activeScene || generatingStory) return;
    setGeneratingStory(true);
    try {
      await generateStoryForScene(activeScene);
    } catch (e: any) {
      alert(e.message || 'Story generation failed');
    } finally {
      setGeneratingStory(false);
    }
  };

  const handleGenerateVoice = async () => {
    if (!activeScene || generatingVoice) return;
    setGeneratingVoice(true);
    try {
      await generateVoiceForScene(activeScene);
    } catch (e: any) {
      alert(e.message || 'Voice generation failed');
    } finally {
      setGeneratingVoice(false);
    }
  };

  /** Run a per-scene generator over scenes sequentially, with live progress. */
  const genErrorRef = useRef('');
  const runForScenes = async (targets: any[], fn: (s: any) => Promise<void>) => {
    setAiGenProgress({ done: 0, total: targets.length });
    let failed = 0;
    for (const s of targets) {
      try {
        await fn(s);
      } catch (e: any) {
        console.warn('Generation failed for scene', s._id, e?.message || e);
        genErrorRef.current = e?.message || String(e);
        failed++;
      }
      setAiGenProgress((p) => (p ? { ...p, done: p.done + 1 } : p));
    }
    setAiGenProgress(null);
    return targets.length - failed;
  };


  /** Chapters uploaded before PDF storage existed can backfill the source
   *  document here — Gemini's whole-chapter generation reads it. */
  const handleStoreChapterPdf = async (file: File) => {
    setStoringPdf(true);
    try {
      const fd = new FormData();
      fd.append('document', file, file.name);
      const res = await fetch(`/api/chapters/${chapterId}/document`, { method: 'POST', body: fd });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'PDF storage failed');
      setChapter(data.data);
      setAiGenMessage('Chapter PDF stored — whole-chapter stories now work with Gemini');
      setTimeout(() => setAiGenMessage(''), 6000);
    } catch (e: any) {
      alert(e.message || 'PDF storage failed');
    } finally {
      setStoringPdf(false);
    }
  };

  /** One AI call over the WHOLE chapter — Gemini reads the stored PDF
   *  visually, Ollama reads the embedded text — returning a cinematic story
   *  per page. Writes Page.aiStory + matching scene narration. */
  const runStoryFromPdf = async (overwrite: boolean) => {
    if (aiGenProgress || generatingStory) return;
    setGeneratingStory(true);
    setAiGenMessage('');
    try {
      const res = await fetch(`/api/chapters/${chapterId}/generate-stories`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overwrite }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Story generation failed');
      await refreshOcrResults();
      setAiGenMessage(
        `Cinematic stories written for ${data.data.stories} pages via ${data.data.provider === 'ollama' ? 'Ollama' : 'Gemini'} ${data.data.scenesUpdated ? ` (${data.data.scenesUpdated} scenes updated)` : ' — now add pages to video to split them into scenes'}` +
          (data.data.memoryUpdated ? ' — chapter remembered for next chapters' : '') +
          (data.data.fallbackReason ? ` — fell back: ${data.data.fallbackReason}` : '')
      );
      setTimeout(() => setAiGenMessage(''), 6000);
    } catch (e: any) {
      alert(e.message || 'Story generation failed');
    } finally {
      setGeneratingStory(false);
    }
  };

  const runVoicesForAll = async (overwrite: boolean) => {
    if (aiGenProgress || generatingVoice) return;
    const speakable = scenes.filter((s) => (ttsLang === 'hi' ? s.narrationHi : s.narration)?.trim());
    const targets = speakable.filter((s) => overwrite || !s.audio?.url);
    if (!speakable.length) {
      setAiGenMessage(
        `No ${ttsLang === 'hi' ? 'Hindi' : 'English'} narration to speak yet — generate the story first.`
      );
      setTimeout(() => setAiGenMessage(''), 5000);
      return;
    }
    if (!targets.length) {
      setAiGenMessage('Every scene already has audio — use "Re-voice all" to regenerate.');
      setTimeout(() => setAiGenMessage(''), 5000);
      return;
    }
    // Batch TTS — one API request for the entire chapter
    setAiGenProgress({ done: 0, total: targets.length });
    setAiGenMessage('Generating voice for all scenes in one request…');
    try {
      const res = await fetch(`/api/chapters/${chapterId}/tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lang: ttsLang, voice: ttsVoice || undefined, overwrite }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Batch voice generation failed');
      // Refresh scenes from server to pick up new audio
      await refreshOcrResults();
      const gen = data.data?.generated || 0;
      const dur = data.data?.totalDuration || 0;
      setAiGenMessage(
        `Voice generated for ${gen} scenes in 1 request` +
        (dur ? ` (${dur}s total audio)` : '') +
        (data.data?.provider ? ` via ${data.data.provider}` : '')
      );
    } catch (e: any) {
      setAiGenMessage(e.message || 'Batch voice generation failed');
    } finally {
      setAiGenProgress(null);
      setTimeout(() => setAiGenMessage(''), 8000);
    }
  };

  /* ---------- Page ops: split, reorder, insert ---------- */

  const movePage = async (page: any, dir: -1 | 1) => {
    const idx = pages.findIndex((p) => p._id === page._id);
    const swapIdx = idx + dir;
    if (idx < 0 || swapIdx < 0 || swapIdx >= pages.length) return;
    const next = [...pages];
    [next[idx], next[swapIdx]] = [next[swapIdx], next[idx]];
    setPages(next); // optimistic — restore from server on failure
    try {
      await fetch(`/api/chapters/${chapterId}/pages/reorder`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pageIds: next.map((p) => p._id) }),
      });
    } catch {
      await refreshOcrResults();
    }
  };

  const addImageAt = (order: number) => {
    insertOrderRef.current = order;
    pageFileInputRef.current?.click();
  };

  const onPageFilePicked = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || addingPage) return;
    setAddingPage(true);
    try {
      const fd = new FormData();
      fd.append('page', file);
      fd.append('order', String(insertOrderRef.current));
      fd.append('insert', 'true'); // shift existing pages up so this one takes the slot
      const res = await fetch(`/api/chapters/${chapterId}/pages`, { method: 'POST', body: fd });
      const data = await res.json();
      if (!data.success) alert(data.error || 'Upload failed');
      else await refreshOcrResults();
    } catch {
      alert('Upload failed');
    } finally {
      setAddingPage(false);
    }
  };

  /** One-click look preset: camera move + camera FX + visual FX + transition. */
  const applyStylePreset = (presetId: string, all: boolean) => {
    const p = STYLE_PRESETS.find((x) => x.id === presetId);
    if (!p) return;
    const targets = all ? scenes : activeScene ? [activeScene] : [];
    targets.forEach((s) => {
      if (!s.imageWidth || !s.imageHeight) return;
      patchScene(s._id, {
        camera: presetCamera(p.camera, aspect, effectiveImageWidth(s), effectiveImageHeight(s)),
        effects: p.effects,
        visualEffect: p.visual,
        transition: p.transition,
      });
    });
    setLastStylePreset(p.id);
  };

  /** Render the current timeline to MP4 and download it. */
  const handleExportVideo = async () => {
    if (exporting || !videoProps.scenes.length) return;
    setExporting(true);
    setExportLabel('Preparing render…');
    const controller = new AbortController();
    exportAbortRef.current = controller;
    player.pause();
    try {
      const blob = await renderVideoToBlob(
        videoProps,
        ({ frame, total }) => setExportLabel(`Encoding ${frame}/${total} (${Math.round((frame / total) * 100)}%)`),
        controller.signal
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(chapter?.title || 'video').replace(/[^a-z0-9]+/gi, '_')}_${aspect.replace(':', 'x')}_${Date.now()}.mp4`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 30_000);
      setExportLabel('Done — MP4 downloaded, saving to chapter…');
      // Persist it as the chapter's renderVideo — the export already has all
      // FX/audio mixed, so it IS the final video.
      const fd = new FormData();
      fd.append('video', new File([blob], `render_${aspect.replace(':', 'x')}.mp4`, { type: 'video/mp4' }));
      fd.append('aspect', aspect);
      const upRes = await fetch(`/api/chapters/${chapterId}/render/upload`, { method: 'POST', body: fd });
      const upData = await upRes.json().catch(() => null);
      if (upData?.success) {
        setChapter((prev: any) => ({ ...prev, renderVideo: upData.data.renderVideo, renderStatus: 'done' }));
        setRenderVideoUrl(upData.data.renderVideo?.url || null);
      }
      setExportLabel(upData?.success ? 'Done — MP4 downloaded & saved' : 'Done — MP4 downloaded (save failed)');
      setTimeout(() => setExportLabel(''), 6000);
    } catch (e: any) {
      if (!controller.signal.aborted) alert(e.message || 'Export failed');
      setExportLabel('');
    } finally {
      exportAbortRef.current = null;
      setExporting(false);
    }
  };

  /** Kick off a server-side FFmpeg render, then poll for completion. */
  const handleServerRender = async () => {
    if (rendering || !scenes.length) return;
    setRendering(true);
    setRenderStatus('rendering');
    setRenderProgress(0);
    setRenderError('');
    setRenderVideoUrl(null);
    try {
      const res = await fetch(`/api/chapters/${chapterId}/render`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ aspect }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Render start failed');

      // Poll progress
      const poll = setInterval(async () => {
        try {
          const r = await fetch(`/api/chapters/${chapterId}/render`);
          const d = await r.json();
          if (!d.success) return;
          setRenderProgress(d.data.progress || 0);
          if (d.data.status === 'done') {
            clearInterval(poll);
            setRenderStatus('done');
            setRenderVideoUrl(d.data.video?.url || null);
            setRendering(false);
          } else if (d.data.status === 'error') {
            clearInterval(poll);
            setRenderStatus('error');
            setRenderError(d.data.error || 'Render failed');
            setRendering(false);
          }
        } catch { /* retry on next tick */ }
      }, 2000);
    } catch (e: any) {
      setRenderStatus('error');
      setRenderError(e.message || 'Render failed');
      setRendering(false);
    }
  };

  /** Delete scenes that have no audio, then refresh the list. */
  const handleRemoveAudioless = async () => {
    const audioless = scenes.filter((s) => !s.audio?.objectKey).length;
    if (!audioless) {
      setAudioCleanMsg('Every scene already has audio');
      setTimeout(() => setAudioCleanMsg(''), 4000);
      return;
    }
    if (!confirm(`Remove ${audioless} scene(s) that have no audio?`)) return;
    try {
      const res = await fetch(`/api/chapters/${chapterId}/remove-audioless`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Remove failed');
      setAudioCleanMsg(`Removed ${data.data.removed} scene(s) without audio`);
      await refreshOcrResults();
      setTimeout(() => setAudioCleanMsg(''), 6000);
    } catch (e: any) {
      setAudioCleanMsg(`Remove failed: ${e.message || 'unknown'}`);
    }
  };

  /** Build ONE enhanced master narration for the chapter — render then muxes
      it onto a silent video (fast), and the preview plays it back. */
  const [masterBuilding, setMasterBuilding] = useState(false);
  const handleBuildMaster = async () => {
    if (masterBuilding) return;
    setMasterBuilding(true);
    setAudioCleanMsg('Building master audio…');
    try {
      const res = await fetch(`/api/chapters/${chapterId}/master-audio`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Build failed');
      // Poll until done
      const iv = setInterval(async () => {
        const s = await fetch(`/api/chapters/${chapterId}/master-audio`).then((r) => r.json()).catch(() => null);
        if (!s?.success) return;
        if (s.data.status === 'done' || s.data.status === 'error') {
          clearInterval(iv);
          setMasterBuilding(false);
          const cRes = await fetch(`/api/chapters/${chapterId}`);
          const cData = await cRes.json();
          if (cData.success) setChapter(cData.data);
          setAudioCleanMsg(s.data.status === 'done' ? `Master audio ready — ${s.data.message}` : s.data.message);
          setTimeout(() => setAudioCleanMsg(''), 8000);
        } else {
          setAudioCleanMsg(`Building master audio… ${s.data.message || `${s.data.progress}%`}`);
        }
      }, 3000);
    } catch (e: any) {
      setMasterBuilding(false);
      setAudioCleanMsg(`Master audio failed: ${e.message || 'unknown'}`);
    }
  };

  /** Global background music — ONE track for every series/chapter (Setting doc 'bgm'). */
  const handleBgmUpload = async (file: File | undefined) => {
    if (!file) return;
    setBgmUploading(true);
    try {
      const fd = new FormData();
      fd.append('music', file);
      const res = await fetch('/api/settings/bgm', { method: 'POST', body: fd });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Upload failed');
      setBgmCfg(data.data.bgm);
    } catch (e: any) {
      alert(`Music upload failed: ${e.message || 'unknown'}`);
    } finally {
      setBgmUploading(false);
      if (bgmInputRef.current) bgmInputRef.current.value = '';
    }
  };

  const handleBgmVolume = async (v: number) => {
    setBgmCfg((prev) => (prev ? { ...prev, volume: v } : prev));
    await fetch('/api/settings/bgm', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ volume: v }),
    }).catch(() => {});
  };

  const handleBgmRemove = async () => {
    if (!confirm('Remove background music? It applies to ALL series/chapters.')) return;
    await fetch('/api/settings/bgm', { method: 'DELETE' }).catch(() => {});
    setBgmCfg(null);
  };

  // EN→HI translation runs as a queued background job; the 5s poller reports
  // progress and handles completion. Pending pages are skipped server-side —
  // a re-run continues where it left off.
  const runTranslateAll = async (overwrite: boolean) => {
    setTranslatingAll(true);
    setOcrSuccessMessage('');
    try {
      const res = await fetch(`/api/chapters/${chapterId}/translate-text`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overwrite }),
      });
      const data = await res.json();
      if (!data.success) {
        alert(data.error || 'Translation failed');
        setTranslatingAll(false);
        return;
      }

      if (data.queued) return; // job poller takes over

      // Synchronous fallback (RabbitMQ unavailable)
      await refreshOcrResults();
      setOcrSuccessMessage(`Translated ${data.done ?? 0} pages to Hindi!`);
      setTimeout(() => setOcrSuccessMessage(''), 6000);
      setTranslatingAll(false);
    } catch (err) {
      console.error(err);
      alert('Translation request failed');
      setTranslatingAll(false);
    }
  };

  // Every 5s: check this chapter's translate jobs. Drives the busy spinner +
  // progress line, refreshes pages and scenes when a job finishes, and
  // reattaches to in-flight work after a reload since job state lives in MongoDB.
  const jobStatesRef = useRef<Map<string, string> | null>(null);
  useEffect(() => {
    let alive = true;

    const tick = async () => {
      try {
        const res = await fetch(`/api/ocr-jobs?chapterId=${chapterId}`);
        const data = await res.json();
        if (!alive || !data.success) return;

        const jobs: any[] = data.data || [];
        const prev = jobStatesRef.current;
        const next = new Map<string, string>();
        const completions: any[] = [];
        let activeJob: any = null;

        for (const j of jobs) {
          next.set(j.jobId, j.status);
          if (j.status === 'queued' || j.status === 'running') {
            if (!activeJob) activeJob = j;
          } else if (prev && prev.has(j.jobId) && prev.get(j.jobId) !== j.status) {
            completions.push(j); // status changed to done/failed since last tick
          }
        }
        jobStatesRef.current = next;

        setTranslatingAll(!!activeJob);
        if (activeJob) {
          setOcrSuccessMessage(
            activeJob.status === 'queued'
              ? `Translate queued (${activeJob.totalPages ?? '?'} pages)…`
              : `Translate: ${activeJob.donePages}/${activeJob.totalPages ?? '?'} pages…`
          );
        }

        for (const j of completions) {
          await refreshOcrResults();
          setOcrSuccessMessage(
            j.status === 'done'
              ? `Translated ${j.donePages} pages to Hindi!`
              : `Translate failed for ${j.failedOrders?.length || 0} page(s) — retry from dashboard.`
          );
          setTimeout(() => setOcrSuccessMessage(''), 6000);
        }
      } catch {}
    };

    const kick = setTimeout(tick, 0);
    const iv = setInterval(tick, 5000);
    return () => {
      alive = false;
      clearTimeout(kick);
      clearInterval(iv);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chapterId]);

  // Add pages as scenes. Tall webtoon pages are split at their panel gaps
  // (detectSceneSegments) so every detected panel becomes its own scene via
  // cut bands; the page's Hindi AI story is distributed across them.
  const addPagesAsScenes = async (pageList: any[]) => {
    if (pageList.length === 0) return;
    setBatchAdding(true);
    try {
      const ordered = [...pageList].sort((a, b) => a.order - b.order);
      const created: any[] = [];
      for (let i = 0; i < ordered.length; i++) {
        const page = ordered[i];
        const image = pageImage(page);
        let size: { width: number; height: number };
        try {
          size = await loadImageSize(image);
        } catch {
          console.warn(`Skipping page ${page.order}: image failed to load`);
          continue;
        }

        let segments = [{ top: 0, bottom: 1 }];
        if (detectScenes && size.height > size.width * 1.4) {
          setAddProgress(`Page ${i + 1}/${ordered.length}: detecting scenes…`);
          try {
            const found = await detectSceneSegments(toVideoSrc(image), size.width, size.height);
            if (found.length > 1) segments = found;
          } catch {
            // detection is best-effort — fall back to a single full-page scene
          }
        }
        let cleanup: BubbleCleanup = { hideBoxes: [], cuts: [] };
        if (hideBubbles) {
          setAddProgress(`Page ${i + 1}/${ordered.length}: removing speech bubbles…`);
          try {
            cleanup = await detectBubbleCleanup(toVideoSrc(image), size.width, size.height);
          } catch {
            // best-effort — scenes are still added with the bubbles visible
          }
        }
        // Keep only scenes that still show something after the white space / bubbles are cut
        const overlap = (a0: number, a1: number, b0: number, b1: number) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
        let live = segments
          .map((seg) => ({
            seg,
            kept: seg.bottom - seg.top - cleanup.cuts.reduce((n, c) => n + overlap(seg.top, seg.bottom, c.top, c.bottom), 0),
          }))
          .filter((x) => x.kept >= 0.02);
        if (live.length === 0) continue;
        // Every scene must get real narration: when the page story is too short for
        // all detected scenes, neighbouring scenes are merged into one.
        const pageStory = page.aiStory || page.extractedTextHi || '';
        const maxScenes = Math.max(1, Math.floor(countWords(pageStory) / MIN_WORDS_PER_SCENE));
        while (pageStory.trim() && live.length > maxScenes) {
          let j = 0;
          for (let q = 1; q < live.length - 1; q++) {
            if (live[q].kept + live[q + 1].kept < live[j].kept + live[j + 1].kept) j = q;
          }
          live.splice(j, 2, { seg: { top: live[j].seg.top, bottom: live[j + 1].seg.bottom }, kept: live[j].kept + live[j + 1].kept });
        }
        const storyParts = splitStoryForSegments(
          page.aiStory || page.extractedTextHi || '',
          live.map((x) => x.kept)
        );

        for (let k = 0; k < live.length; k++) {
          const seg = live[k].seg;
          setAddProgress(
            `Adding page ${i + 1}/${ordered.length}${live.length > 1 ? ` — scene ${k + 1}/${live.length}` : ''}…`
          );
          const cuts = normalizeCuts([
            ...(seg.top > 0.0005 ? [{ top: 0, bottom: seg.top }] : []),
            ...(seg.bottom < 0.9995 ? [{ top: seg.bottom, bottom: 1 }] : []),
            ...cleanup.cuts,
          ]);
          const effH = size.height * keptFraction(cuts);
          const res = await fetch('/api/scenes', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              chapterId,
              pageId: page._id,
              order: nextOrder(created.length),
              title: live.length > 1 ? `Page ${page.order} · S${k + 1}` : `Page ${page.order}`,
              narration: '',
              narrationHi: storyParts[k] || '',
              dialogue: '',
              // Duration = time a normal narrator needs to say this scene's text
              duration: (storyParts[k] || '').trim() ? narrationSeconds(storyParts[k]) : 3,
              image,
              imageWidth: size.width,
              imageHeight: size.height,
              cuts,
              sourceRange: { top: seg.top, bottom: seg.bottom },
              hideBoxes: cleanup.hideBoxes,
              camera: defaultCamera(aspect, size.width, effH),
              effects: 'none',
              visualEffect: localStorage.getItem('studio-default-vfx') || 'none',
              transition: defaultTransition,
              zoom: 1,
            }),
          });
          const data = await res.json();
          if (data.success) created.push(cleanScene(data.data));
        }
      }
      setScenes((prev) => [...prev, ...created]);
      if (created.length > 0 && !activeSceneId) setActiveSceneId(created[0]._id);
      setSelectedPageIds([]);
      // Auto-cut blank gaps on the pages just added
      await autoCutBlankGapsAll(created, true);
    } catch (err) {
      console.error(err);
      alert('Error adding pages to the video');
    } finally {
      setBatchAdding(false);
      setAddProgress('');
    }
  };

  // Toggle Page Selection Checkbox
  const togglePageSelection = (pageId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectedPageIds((prev) =>
      prev.includes(pageId) ? prev.filter((id) => id !== pageId) : [...prev, pageId]
    );
  };

  // Select all / Deselect all pages
  const toggleSelectAllPages = () => {
    if (selectedPageIds.length === pages.length) {
      setSelectedPageIds([]);
    } else {
      setSelectedPageIds(pages.map((p) => p._id));
    }
  };

  // Toggle Scene Selection Checkbox
  const toggleSceneSelection = (sceneId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectedSceneIds((prev) =>
      prev.includes(sceneId) ? prev.filter((id) => id !== sceneId) : [...prev, sceneId]
    );
  };

  const deleteScenes = async (ids: string[]) => {
    await Promise.all(ids.map((id) => fetch(`/api/scenes/${id}`, { method: 'DELETE' })));
    const remaining = scenes.filter((s) => !ids.includes(s._id));
    setScenes(remaining);
    if (activeSceneId && ids.includes(activeSceneId)) setActiveSceneId(remaining[0]?._id || null);
    setSelectedSceneIds((prev) => prev.filter((id) => !ids.includes(id)));
  };

  // Batch Delete Selected Scenes
  const handleBatchDeleteScenes = async () => {
    if (selectedSceneIds.length === 0) return;
    if (!confirm(`Delete ${selectedSceneIds.length} selected scenes?`)) return;

    setBatchDeleting(true);
    try {
      await deleteScenes(selectedSceneIds);
    } catch (e) {
      console.error(e);
      alert('Failed to delete some scenes');
    } finally {
      setBatchDeleting(false);
    }
  };

  // Batch Set Duration for Selected Scenes
  const handleBatchSetDuration = (seconds: number) => {
    selectedSceneIds.forEach((id) => patchScene(id, { duration: seconds }));
  };

  // Swap a scene with its neighbour in the sequence
  const handleMoveScene = async (sceneId: string, dir: -1 | 1) => {
    const idx = scenes.findIndex((s) => s._id === sceneId);
    const other = scenes[idx + dir];
    if (idx < 0 || !other) return;
    const a = scenes[idx];
    const reordered = [...scenes];
    reordered[idx] = { ...other, order: a.order };
    reordered[idx + dir] = { ...a, order: other.order };
    setScenes(reordered);
    setSaveStatus('saving');
    try {
      await Promise.all([
        fetch(`/api/scenes/${a._id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ order: other.order }),
        }),
        fetch(`/api/scenes/${other._id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ order: a.order }),
        }),
      ]);
      markSaved();
    } catch {
      setSaveStatus('unsaved');
    }
  };

  // Cut the scene under the playhead into two scenes whose cameras meet at the cut
  const handleSplitAtPlayhead = async () => {
    if (playheadSceneIdx < 0) return;
    const vs = videoProps.scenes[playheadSceneIdx];
    const sceneIdx = scenes.findIndex((s) => s._id === vs.id);
    const scene = scenes[sceneIdx];
    const local = playheadFrame - timeline.starts[playheadSceneIdx];
    if (local < FPS * 0.5 || vs.durationInFrames - local < FPS * 0.5) {
      alert('Move the playhead at least 0.5s inside a scene to split it.');
      return;
    }
    setSplitting(true);
    try {
      const [camA, camB] = splitCamera(vs.camera, local / (vs.durationInFrames - 1));
      const durA = Math.round((local / FPS) * 10) / 10;
      const durB = Math.max(0.5, Math.round(((vs.durationInFrames - local) / FPS) * 10) / 10);

      // Make room right after the split scene
      const after = scenes.slice(sceneIdx + 1);
      await Promise.all(
        after.map((s) =>
          fetch(`/api/scenes/${s._id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ order: (s.order || 0) + 1 }),
          })
        )
      );
      await fetch(`/api/scenes/${scene._id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ camera: camA, duration: durA }),
      });
      const res = await fetch('/api/scenes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          chapterId,
          pageId: scene.pageId,
          order: (scene.order || 0) + 1,
          title: `${scene.title} (cont.)`,
          narration: '',
          narrationHi: '',
          dialogue: '',
          duration: durB,
          image: scene.image,
          imageWidth: scene.imageWidth,
          imageHeight: scene.imageHeight,
          cuts: scene.cuts || [],
          hideBoxes: scene.hideBoxes || [],
          camera: camB,
          effects: scene.effects,
          visualEffect: scene.visualEffect || 'none',
          transition: 'none',
          zoom: 1,
        }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Split failed');

      setScenes([
        ...scenes.slice(0, sceneIdx),
        { ...scene, camera: camA, duration: durA },
        cleanScene(data.data),
        ...after.map((s) => ({ ...s, order: (s.order || 0) + 1 })),
      ]);
      setActiveSceneId(data.data._id);
      markSaved();
    } catch (e: any) {
      console.error(e);
      alert(e.message || 'Failed to split scene');
    } finally {
      setSplitting(false);
    }
  };

  // Audio Recording & Upload
  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) audioChunksRef.current.push(event.data);
      };

      recorder.onstop = async () => {
        const audioBlob = new Blob(audioChunksRef.current, { type: 'audio/webm' });
        const file = new File([audioBlob], `voiceover_${Date.now()}.webm`, { type: 'audio/webm' });
        await uploadAudioFile(file);
      };

      recorder.start();
      setIsRecording(true);
    } catch (err) {
      console.error(err);
      alert('Microphone access denied or not available');
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && isRecording) {
      mediaRecorderRef.current.stop();
      setIsRecording(false);
      mediaRecorderRef.current.stream.getTracks().forEach((track) => track.stop());
    }
  };

  const uploadAudioFile = async (file: File) => {
    if (!activeScene) return;
    setUploadingAudio(true);
    try {
      const formData = new FormData();
      formData.append('audioFile', file);

      const res = await fetch(`/api/scenes/${activeScene._id}/audio`, {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (data.success) {
        setScenes((prev) => prev.map((s) => (s._id === data.data._id ? cleanScene(data.data) : s)));
      }
    } catch (e) {
      console.error(e);
      alert('Audio upload failed');
    } finally {
      setUploadingAudio(false);
    }
  };

  const handleAudioUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      await uploadAudioFile(file);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col">
        <Navbar />
        <div className="flex-1 flex items-center justify-center">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-500" />
        </div>
      </div>
    );
  }

  const totalSeconds = timeline.durationInFrames / FPS;
  const activeVideoIdx = activeScene ? videoProps.scenes.findIndex((s) => s.id === activeScene._id) : -1;
  const activeCamera = activeScene?.imageWidth ? sceneCamera(activeScene, aspect) : null;
  const liveKeyframe =
    activeCamera && activeVideoIdx >= 0 && activeVideoIdx === playheadSceneIdx
      ? interpolateCamera(
          activeCamera,
          (playheadFrame - timeline.starts[activeVideoIdx]) /
            Math.max(1, videoProps.scenes[activeVideoIdx].durationInFrames - 1)
        )
      : null;
  // Translate progress — derived from page fields, so counts are correct after a reload.
  // Stage gating: 1) chapter story on every page → 2) scenes detected + added → 3) voice
  const pagesWithStory = pages.filter((p) => p.aiStory?.trim()).length;
  const stage1Done = pages.length > 0 && pagesWithStory === pages.length;
  const scenesWithStory = scenes.filter((s) => s.narrationHi?.trim()).length;
  // Voice unlocks as soon as ANY scene has narration (scenes without text stay silent)
  const storyDone = scenes.length > 0 && scenesWithStory > 0;
  const translatableCount = pages.filter((p) => ((p.aiStory || p.extractedText) || '').trim()).length;
  const pendingTranslate = pages.filter(
    (p) => ((p.aiStory || p.extractedText) || '').trim() && !(p.extractedTextHi || '').trim()
  ).length;
  const activeCleanupCount = (activeScene?.cuts?.length || 0) + (activeScene?.hideBoxes?.length || 0);
  const cameraFxValue = ['none', 'shake', 'pulse', 'float', 'heartbeat', 'zoom-pulse', 'breathe'].includes(activeScene?.effects) ? activeScene.effects : 'none';

  return (
    <div className="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col select-none">
      <Navbar />

      {/* Top Studio Header */}
      <header className="bg-neutral-900 border-b border-neutral-800 px-6 py-3 flex items-center justify-between shadow-md">
        <div className="flex items-center space-x-4">
          <Link
            href={chapter?.seriesId ? `/series/${chapter.seriesId}` : '/'}
            className="p-2 rounded-xl bg-neutral-800 hover:bg-neutral-700 text-neutral-300 hover:text-white transition-colors"
          >
            <ArrowLeft className="w-5 h-5" />
          </Link>
          <div>
            <div className="flex items-center space-x-2">
              <h1 className="text-base font-bold text-white flex items-center space-x-2">
                <Film className="w-4 h-4 text-purple-400" />
                <span>Webtoon Video Studio</span>
              </h1>
              <span className="text-[10px] bg-indigo-500/20 text-indigo-400 font-bold px-2 py-0.5 rounded-full border border-indigo-500/30">
                Ch. {chapter?.chapterNumber}
              </span>
            </div>
            <p className="text-xs text-neutral-400">
              {chapter?.title} • {scenes.length} Scenes • {totalSeconds.toFixed(1)}s • {frameSize.width}×{frameSize.height} @ {FPS}fps
            </p>
          </div>
        </div>

        <div className="flex items-center space-x-3">
          <button
            type="button"
            onClick={
              exporting
                ? () => exportAbortRef.current?.abort()
                : () => {
                    player.pause();
                    exportPlayer.seekTo(0);
                    setShowExportPreview(true);
                  }
            }
            disabled={!exporting && videoProps.scenes.length === 0}
            className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow disabled:opacity-50"
            title={exporting ? 'Click to cancel render' : 'Preview the video, then render it to MP4'}
          >
            {exporting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
            <span>{exporting ? exportLabel : 'Preview & Export'}</span>
          </button>

          {/* Server-side FFmpeg render */}
          <button
            type="button"
            onClick={handleServerRender}
            disabled={rendering || scenes.length === 0}
            className="bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow"
            title="Render video on the server with FFmpeg and save to cloud for preview/download"
          >
            {rendering ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />}
            <span>{rendering ? `Rendering ${renderProgress}%` : 'Render & Save'}</span>
          </button>
          {renderStatus === 'done' && renderVideoUrl && (
            <a
              href={renderVideoUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="bg-emerald-600/30 hover:bg-emerald-600/50 text-emerald-300 border border-emerald-500/30 px-3 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all"
              title="Download the rendered MP4 from cloud"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Download MP4</span>
            </a>
          )}
          {renderStatus === 'error' && renderError && (
            <span className="text-red-400 text-[10px] max-w-[150px] truncate" title={renderError}>Render failed</span>
          )}

          <Link
            href={`/chapters/${chapterId}/teleprompter`}
            className="bg-amber-600 hover:bg-amber-500 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow"
            title="Open the teleprompter — read the script scene by scene while recording your voice"
          >
            <BookOpen className="w-3.5 h-3.5" />
            <span>Teleprompter</span>
          </Link>

          {/* Audio cleanup — dedicated review page: preview cleaned audio, then save per-scene */}
          <Link
            href={`/chapters/${chapterId}/audio-cleanup`}
            className="bg-cyan-700 hover:bg-cyan-600 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow"
            title="Open the audio cleanup page — denoise + enhance every scene's voice, preview before you save"
          >
            <Wand2 className="w-3.5 h-3.5" />
            <span>Audio Cleanup</span>
          </Link>
          <button
            type="button"
            onClick={handleBuildMaster}
            disabled={masterBuilding}
            className="bg-violet-700 hover:bg-violet-600 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow disabled:opacity-60"
            title="Combine all scene voices into ONE enhanced master track — render then only muxes it (much faster) and preview plays the final mix"
          >
            {masterBuilding ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Volume2 className="w-3.5 h-3.5" />}
            <span>{chapter?.masterAudio?.url ? 'Rebuild Master' : 'Master Audio'}</span>
          </button>
          {audioCleanMsg && (
            <span className="text-cyan-300 text-[10px] font-semibold max-w-[170px] leading-tight">{audioCleanMsg}</span>
          )}

          <button
            type="button"
            onClick={() => setShowPublishPanel(true)}
            className="bg-gradient-to-r from-indigo-600 via-purple-600 to-pink-600 hover:from-indigo-500 hover:via-purple-500 hover:to-pink-500 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow"
          >
            <Globe className="w-3.5 h-3.5" />
            <span>Publish Everywhere</span>
          </button>

          {/* Manual Save (when auto-save is off) */}
          {!autoSave && saveStatus === 'unsaved' && (
            <button
              type="button"
              onClick={saveAllPending}
              className="bg-indigo-600 hover:bg-indigo-500 text-white px-3 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 transition-all shadow"
            >
              <Save className="w-3.5 h-3.5" />
              <span>Save</span>
            </button>
          )}

          {/* Auto-save toggle */}
          <button
            type="button"
            onClick={toggleAutoSave}
            className="flex items-center space-x-1.5 text-xs text-neutral-400 bg-neutral-950 px-3 py-1.5 rounded-xl border border-neutral-800 hover:text-white transition-colors"
            title={autoSave ? 'Auto-save is ON — changes save automatically' : 'Auto-save is OFF — click Save to persist changes'}
          >
            {autoSave ? <ToggleRight className="w-4 h-4 text-emerald-400" /> : <ToggleLeft className="w-4 h-4 text-neutral-500" />}
            <span>Auto-Save</span>
          </button>

          <div className="flex items-center space-x-2 text-xs text-neutral-400 bg-neutral-950 px-3 py-1.5 rounded-xl border border-neutral-800">
            {saveStatus === 'saving' && (
              <span className="text-amber-400 flex items-center space-x-1">
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>Saving...</span>
              </span>
            )}
            {saveStatus === 'saved' && <span className="text-emerald-400">Saved ({lastSaved})</span>}
            {saveStatus === 'unsaved' && <span className="text-amber-400">Unsaved changes</span>}
          </div>
        </div>
      </header>

      {/* Main Studio Layout */}
      <div className="flex-1 grid grid-cols-1 xl:grid-cols-12 xl:h-[calc(100vh-120px)] overflow-hidden">
        {/* Left: Scenes Sequence & Pages */}
        <div className="xl:col-span-3 bg-neutral-900 border-r border-neutral-800 p-4 flex flex-col overflow-y-auto space-y-6">
          {/* Scenes Sequence Section */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-bold text-neutral-300 uppercase tracking-wider flex items-center space-x-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-400" />
                <span>Scenes Sequence ({scenes.length})</span>
              </h3>
              {scenes.length > 0 && (
                <button
                  onClick={() => {
                    if (selectedSceneIds.length === scenes.length) setSelectedSceneIds([]);
                    else setSelectedSceneIds(scenes.map((s) => s._id));
                  }}
                  className="text-[11px] text-indigo-400 hover:text-indigo-300 font-medium"
                >
                  {selectedSceneIds.length === scenes.length ? 'Clear' : 'Select All'}
                </button>
              )}
            </div>

            {/* Batch Scene Action Bar */}
            {selectedSceneIds.length > 0 && (
              <div className="mb-3 p-2.5 bg-indigo-950/60 border border-indigo-800/80 rounded-xl space-y-2">
                <div className="flex items-center justify-between text-xs text-indigo-200">
                  <span className="font-semibold">{selectedSceneIds.length} scenes selected</span>
                  <div className="flex items-center space-x-1">
                    {[3, 5, 10].map((sec) => (
                      <button
                        key={sec}
                        onClick={() => handleBatchSetDuration(sec)}
                        className="px-2 py-0.5 bg-neutral-900 hover:bg-neutral-800 text-[10px] rounded text-neutral-300"
                      >
                        {sec}s
                      </button>
                    ))}
                  </div>
                </div>
                <button
                  onClick={handleBatchDeleteScenes}
                  disabled={batchDeleting}
                  className="w-full bg-red-600/80 hover:bg-red-600 text-white text-xs font-semibold py-1.5 rounded-lg flex items-center justify-center space-x-1.5 transition-all"
                >
                  {batchDeleting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
                  <span>Delete Selected ({selectedSceneIds.length})</span>
                </button>
              </div>
            )}

            {scenes.length === 0 ? (
              <div className="p-4 rounded-xl bg-neutral-950 border border-neutral-800 text-center text-xs text-neutral-500">
                No scenes yet. Use <strong className="text-neutral-300">Add All Pages to Video</strong> below to build the
                webtoon video.
              </div>
            ) : (
              <div className="space-y-2 max-h-[300px] overflow-y-auto pr-1">
                {scenes.map((scene, idx) => {
                  const isChecked = selectedSceneIds.includes(scene._id);
                  const isCurrent = activeScene?._id === scene._id;
                  return (
                    <div
                      key={scene._id}
                      onClick={() => seekToScene(scene._id)}
                      className={`p-2 rounded-xl border cursor-pointer flex items-center space-x-2.5 transition-all ${
                        isCurrent
                          ? 'bg-indigo-600/20 border-indigo-500 text-white ring-1 ring-indigo-500/40'
                          : 'bg-neutral-950 border-neutral-800 text-neutral-300 hover:border-neutral-700'
                      }`}
                    >
                      <button
                        onClick={(e) => toggleSceneSelection(scene._id, e)}
                        className="text-neutral-400 hover:text-indigo-400 p-0.5"
                      >
                        {isChecked ? (
                          <CheckSquare className="w-4 h-4 text-indigo-400" />
                        ) : (
                          <Square className="w-4 h-4 text-neutral-500" />
                        )}
                      </button>

                      <div className="relative w-9 h-12 rounded-md overflow-hidden bg-neutral-900 flex-shrink-0 border border-neutral-800">
                        <img
                          src={scene.image}
                          alt={scene.title}
                          referrerPolicy="no-referrer"
                          className="w-full h-full object-cover object-top"
                        />
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold truncate">
                            {idx + 1}. {scene.title}
                          </span>
                          <span className="text-[10px] text-neutral-400 font-mono">{scene.duration || 5}s</span>
                        </div>
                        <p className="text-[10px] text-neutral-400 truncate mt-0.5">
                          {scene.narration ? scene.narration : <span className="italic text-neutral-600">No narration</span>}
                        </p>
                      </div>

                      <div className="flex flex-col">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleMoveScene(scene._id, -1);
                          }}
                          disabled={idx === 0}
                          className="text-neutral-500 hover:text-white disabled:opacity-20"
                          title="Move up"
                        >
                          <ChevronUp className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleMoveScene(scene._id, 1);
                          }}
                          disabled={idx === scenes.length - 1}
                          className="text-neutral-500 hover:text-white disabled:opacity-20"
                          title="Move down"
                        >
                          <ChevronDown className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Add Scene from Pages Section */}
          <div className="border-t border-neutral-800 pt-4 flex-1 flex flex-col">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-bold text-neutral-300 uppercase tracking-wider">
                Chapter Pages ({pages.length})
              </h3>
              <button
                onClick={toggleSelectAllPages}
                className="text-[11px] text-indigo-400 hover:text-indigo-300 font-medium"
              >
                {selectedPageIds.length === pages.length ? 'Clear' : 'Select All'}
              </button>
            </div>

            <div className="mb-3 space-y-2">
              {/* 5. AI story (Ollama/Gemini) + Kokoro voiceovers for all scenes */}
              <div className="border border-neutral-800 rounded-xl p-2.5 space-y-2 bg-neutral-950/60">
                <p className="text-[10px] font-semibold text-neutral-400 uppercase">
                  1. Chapter Story (Hindi) {stage1Done ? '✓' : `(${pagesWithStory}/${pages.length} pages)`}
                </p>
                {chapter && !/\.pdf$/i.test(chapter.originalCbz?.objectKey || '') && (
                  <div className="bg-amber-950/40 border border-amber-700/40 rounded-xl p-2.5 space-y-1.5">
                    <p className="text-[10px] text-amber-300/90 leading-snug">
                      No chapter PDF stored — Gemini needs it for whole-chapter stories. Upload it once:
                    </p>
                    <button
                      type="button"
                      onClick={() => pdfDocInputRef.current?.click()}
                      disabled={storingPdf}
                      className="w-full bg-amber-600/80 hover:bg-amber-500 text-white text-[11px] font-bold py-1.5 px-3 rounded-lg flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                    >
                      {storingPdf ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                      <span>{storingPdf ? 'Storing…' : 'Store chapter PDF'}</span>
                    </button>
                  </div>
                )}
                <input
                  ref={pdfDocInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) handleStoreChapterPdf(f);
                    e.target.value = '';
                  }}
                />
                <div className="space-y-2">
              {/* Optional: translate raw page text EN → HI */}
              <p className="text-[10px] text-neutral-500">Optional — 
                {pendingTranslate} of {translatableCount} page(s) with text pending translation
              </p>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => runTranslateAll(false)}
                  disabled={translatingAll || translatableCount === 0}
                  className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                  title="Translate page text to Hindi with the active AI provider (pending pages only)"
                >
                  {translatingAll ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Languages className="w-3.5 h-3.5 text-cyan-400" />
                  )}
                  <span>Translate text to Hindi</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (confirm('Re-translate ALL pages and REPLACE existing Hindi narration?'))
                      runTranslateAll(true);
                  }}
                  disabled={translatingAll || translatableCount === 0}
                  className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                  title="Translate every page again and overwrite Hindi text"
                >
                  <RefreshCw className="w-3.5 h-3.5 text-amber-400" />
                  <span>Re-translate</span>
                </button>
              </div>

              {ocrSuccessMessage && (
                <div className="p-2 bg-emerald-950/60 border border-emerald-800/80 rounded-xl text-[11px] text-emerald-300 text-center animate-fade-in">
                  ✓ {ocrSuccessMessage}
                </div>
              )}

                </div>
                <button
                  type="button"
                  onClick={() => {
                    if (!stage1Done || confirm('Regenerate the story for ALL pages and REPLACE existing narration?')) runStoryFromPdf(true);
                  }}
                  disabled={!!aiGenProgress || generatingStory || pages.length === 0}
                  className="w-full bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white text-xs font-bold py-2.5 px-3 rounded-xl flex items-center justify-center space-x-2 shadow-lg transition-all disabled:opacity-50"
                  title="Send the ENTIRE chapter PDF to Gemini (reads the pages visually) or Ollama (embedded text) — one call writes a cinematic story for every scene"
                >
                  {generatingStory ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Sparkles className="w-4 h-4" />
                  )}
                  <span>{generatingStory ? 'Reading chapter & writing story…' : stage1Done ? 'Regenerate chapter story (AI)' : 'Story from whole chapter (AI)'}</span>
                </button>
                <button
                  type="button"
                  onClick={openStoryEditor}
                  disabled={pages.length === 0 || !!aiGenProgress || generatingStory}
                  className="w-full bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                  title="Read and correct the whole chapter story (and its recap) before adding pages to the video"
                >
                  <Wand2 className="w-3.5 h-3.5 text-amber-400" />
                  <span>Edit chapter story</span>
                </button>
              </div>
              <div className={`space-y-2 ${stage1Done ? '' : 'opacity-50 pointer-events-none'}`}>
                <p className="text-[10px] font-semibold text-neutral-400 uppercase">
                  2. Detect Scenes + Add Pages {scenes.length > 0 ? '✓' : !stage1Done ? '🔒 write the chapter story first' : ''}
                </p>
              <button
                type="button"
                onClick={() => addPagesAsScenes(selectedPageIds.length > 0 ? pages.filter((p) => selectedPageIds.includes(p._id)) : pages)}
                disabled={batchAdding || pages.length === 0 || !stage1Done}
                className="w-full bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white text-xs font-bold py-2.5 px-4 rounded-xl flex items-center justify-center space-x-2 shadow-lg transition-all disabled:opacity-50"
              >
                {batchAdding ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>{addProgress || 'Adding…'}</span>
                  </>
                ) : (
                  <>
                    <Video className="w-4 h-4" />
                    <span>
                      {selectedPageIds.length > 0
                        ? `2. Add Selected (${selectedPageIds.length}) to Video`
                        : `2. Add All Pages to Video (${pages.length})`}
                    </span>
                  </>
                )}
              </button>
              <label className="flex items-center gap-2 text-[11px] text-neutral-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={detectScenes}
                  onChange={(e) => {
                    setDetectScenes(e.target.checked);
                    localStorage.setItem('studio-detect-scenes', e.target.checked ? 'on' : 'off');
                  }}
                  className="accent-indigo-500"
                />
                Split tall pages into detected scenes
              </label>
              <button
                type="button"
                onClick={() => alignScenes(scenes)}
                disabled={!!aiGenProgress || batchAdding || scenes.length === 0}
                className="w-full bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                title="Optional: a vision model reads each scene's own speech bubbles + action, then the narration is rewritten to match exactly that scene — costs 2 AI requests per scene"
              >
                <RefreshCw className="w-3.5 h-3.5 text-cyan-400" />
                <span>Match narration to scenes</span>
              </button>
              <label className="flex items-center gap-2 text-[11px] text-neutral-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={hideBubbles}
                  onChange={(e) => {
                    setHideBubbles(e.target.checked);
                    localStorage.setItem('studio-hide-bubbles', e.target.checked ? 'on' : 'off');
                  }}
                  className="accent-indigo-500"
                />
                Hide speech bubbles in the video
              </label>
              <button
                type="button"
                onClick={() => hideBubblesOnScenes(scenes)}
                disabled={bubbleProgress || batchAdding || scenes.length === 0}
                className="w-full bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                title="Detect speech bubbles on every scene and mask them (you can still fine-tune with the Hide Box tool)"
              >
                {bubbleProgress ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5 text-cyan-400" />}
                <span>Hide bubbles on all scenes</span>
              </button>
              <button
                type="button"
                onClick={fitTextAndDurations}
                disabled={scenes.length === 0}
                className="w-full bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                title="Fill scenes that have no narration from their page story, and set every scene's length to the time needed to say its text"
              >
                <Timer className="w-3.5 h-3.5 text-cyan-400" />
                <span>Fill text + set durations from words</span>
              </button>
              <div>
                <label className="block text-[10px] font-semibold text-neutral-400 uppercase mb-1">
                  New Scene Transition
                </label>
                <select
                  value={defaultTransition}
                  onChange={(e) => changeDefaultTransition(e.target.value)}
                  className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                >
                  {TRANSITION_OPTIONS.map((t) => (
                    <option key={t.id} value={t.id}>{t.label}</option>
                  ))}
                </select>
                <p className="text-[10px] text-neutral-500 mt-1">
                  Applied to every scene you add — change any scene afterwards in its editor.
                </p>
              </div>

              </div>
              <div className={`border border-neutral-800 rounded-xl p-2.5 space-y-2 bg-neutral-950/60 ${storyDone ? '' : 'opacity-50 pointer-events-none'}`}>
                <p className="text-[10px] font-semibold text-neutral-400 uppercase">
                  3. Voice {storyDone ? `(${scenesWithStory}/${scenes.length} scenes have narration)` : '🔒 add scenes with story first'}
                </p>
                <div className="flex gap-2">
                  <select
                    value={ttsLang}
                    onChange={(e) => changeTtsLang(e.target.value === 'hi' ? 'hi' : 'en')}
                    className="w-16 bg-neutral-950 border border-neutral-800 rounded-lg px-1.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                    title="Narration language to speak"
                  >
                    <option value="en">EN</option>
                    <option value="hi">HI</option>
                  </select>
                  <select
                    value={ttsVoice}
                    onChange={(e) => changeTtsVoice(e.target.value)}
                    className="flex-1 min-w-0 bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                    title="TTS voice (configured in /settings)"
                  >
                    <option value="">Auto voice</option>
                    {kokoroVoices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => runVoicesForAll(false)}
                    disabled={!!aiGenProgress || !storyDone || !kokoroAvailable}
                    className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                    title={
                      kokoroAvailable
                        ? `Generate voice for all scenes in 1 request (speaks ${ttsLang === 'hi' ? 'Hindi' : 'English'} narration)`
                        : 'TTS provider not ready — check /settings'
                    }
                  >
                    <Volume2 className="w-3.5 h-3.5 text-emerald-400" />
                    <span>Voices (missing)</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (confirm('Regenerate voiceover for ALL scenes in 1 request and REPLACE existing audio?'))
                        runVoicesForAll(true);
                    }}
                    disabled={!!aiGenProgress || !storyDone || !kokoroAvailable}
                    className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white text-xs font-semibold py-2 px-2 rounded-xl flex items-center justify-center space-x-1.5 transition-all disabled:opacity-50"
                    title="Re-generate voiceover for every scene in 1 request"
                  >
                    <RefreshCw className="w-3.5 h-3.5 text-amber-400" />
                    <span>Re-voice all</span>
                  </button>
                </div>
                {aiGenProgress && (
                  <p className="text-[10px] text-indigo-300 text-center">
                    Generating… {aiGenProgress.done}/{aiGenProgress.total}
                  </p>
                )}
                {aiGenMessage && (
                  <div className="p-2 bg-emerald-950/60 border border-emerald-800/80 rounded-xl text-[11px] text-emerald-300 text-center animate-fade-in">
                    ✓ {aiGenMessage}
                  </div>
                )}
              </div>
              <Link
                href={`/chapters/${chapterId}/split`}
                className="w-full bg-neutral-900 hover:bg-neutral-800 border border-neutral-700 text-neutral-200 text-xs font-bold py-2 rounded-xl flex items-center justify-center space-x-1.5 transition-colors"
              >
                <Scissors className="w-3.5 h-3.5 text-rose-400" />
                <span>Open Page Splitter</span>
              </Link>
              <p className="text-[10px] text-neutral-500 leading-relaxed">
                Pages are added in reading order as full webtoon scenes that scroll top → bottom, with page text as
                narration. Adjust the camera, cut scenes at the playhead, and add effects in the editor.
              </p>
            </div>

            {/* Pages Grid */}
            <div className="grid grid-cols-3 gap-2 overflow-y-auto max-h-[360px] pr-1">
              {pages.map((page, idx) => {
                const isSelected = selectedPageIds.includes(page._id);
                const hasText = Boolean((page.aiStory || page.extractedText || '').trim());
                return (
                  <div
                    key={page._id}
                    className={`group relative aspect-[3/4] bg-neutral-950 rounded-lg overflow-hidden border transition-all ${
                      isSelected ? 'border-indigo-500 ring-2 ring-indigo-500/40' : 'border-neutral-800 hover:border-neutral-700'
                    }`}
                  >
                    <img
                      src={pageImage(page)}
                      alt={`Page ${page.order}`}
                      referrerPolicy="no-referrer"
                      className="w-full h-full object-cover object-top"
                    />

                    {/* Checkbox Toggle */}
                    <div
                      onClick={(e) => togglePageSelection(page._id, e)}
                      className="absolute top-1 left-1 z-10 bg-neutral-950/80 rounded p-0.5 cursor-pointer"
                    >
                      {isSelected ? (
                        <CheckSquare className="w-3.5 h-3.5 text-indigo-400" />
                      ) : (
                        <Square className="w-3.5 h-3.5 text-neutral-400 hover:text-white" />
                      )}
                    </div>

                    {/* Text indicator badge (page carries embedded/PDF text) */}
                    {hasText && (
                      <div
                        title={`${page.ocrProvider || 'pdf'} • EN: ${(page.aiStory || page.extractedText || '').slice(0, 100)}…${
                          page.extractedTextHi ? `\nHI: ${page.extractedTextHi.slice(0, 100)}…` : ''
                        }`}
                        className="absolute top-1 right-1 z-10 bg-purple-600/90 text-white rounded px-1 py-0.5 text-[8px] font-bold shadow flex items-center space-x-0.5"
                      >
                        <Sparkles className="w-2 h-2" />
                        <span>TXT</span>
                      </div>
                    )}

                    {/* Hover Add Button */}
                    <div
                      onClick={() => !batchAdding && addPagesAsScenes([page])}
                      className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity cursor-pointer"
                      title="Add this page to the video"
                    >
                      <span className="bg-indigo-600 text-white p-1.5 rounded-full shadow">
                        <Plus className="w-3.5 h-3.5" />
                      </span>
                    </div>

                    <div className="absolute bottom-1 right-1 bg-neutral-950/80 px-1 py-0.5 rounded text-[9px] font-bold text-neutral-300 pointer-events-none">
                      #{page.order}
                    </div>

                    {/* Page tools — split / reorder / insert (appear on hover) */}
                    <div className="absolute bottom-6 left-1/2 -translate-x-1/2 z-10 flex items-center space-x-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                      <Link
                        href={`/chapters/${chapterId}/split`}
                        title="Open page splitter"
                        onClick={(e) => e.stopPropagation()}
                        className="bg-neutral-950/85 hover:bg-rose-600 text-white p-1 rounded transition-colors flex"
                      >
                        <Scissors className="w-3 h-3" />
                      </Link>
                      <button
                        type="button"
                        title="Move earlier"
                        disabled={idx === 0}
                        onClick={(e) => { e.stopPropagation(); movePage(page, -1); }}
                        className="bg-neutral-950/85 hover:bg-indigo-600 text-white p-1 rounded transition-colors disabled:opacity-40"
                      >
                        <ChevronUp className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        title="Move later"
                        disabled={idx === pages.length - 1}
                        onClick={(e) => { e.stopPropagation(); movePage(page, 1); }}
                        className="bg-neutral-950/85 hover:bg-indigo-600 text-white p-1 rounded transition-colors disabled:opacity-40"
                      >
                        <ChevronDown className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        title="Insert a new image after this page"
                        onClick={(e) => { e.stopPropagation(); addImageAt(page.order + 1); }}
                        className="bg-neutral-950/85 hover:bg-emerald-600 text-white p-1 rounded transition-colors"
                      >
                        <Plus className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                );
              })}

              {/* Append a new page image at the end */}
              <button
                type="button"
                onClick={() => addImageAt((pages[pages.length - 1]?.order || 0) + 1)}
                disabled={addingPage}
                className="aspect-[3/4] border border-dashed border-neutral-700 rounded-lg text-neutral-500 hover:text-white hover:border-indigo-500 flex flex-col items-center justify-center space-y-1 text-[10px] font-semibold transition-colors disabled:opacity-50"
                title="Upload a new page image at the end"
              >
                {addingPage ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
                <span>{addingPage ? 'Uploading…' : 'Add image'}</span>
              </button>
            </div>
            <input
              ref={pageFileInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={onPageFilePicked}
            />
          </div>
        </div>

        {/* Center: Player + Timeline */}
        <div className="xl:col-span-6 flex flex-col bg-neutral-950 overflow-y-auto">
          <div className="bg-neutral-900 border-b border-neutral-800 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center space-x-1.5">
              <span className="text-[11px] text-neutral-400 font-semibold uppercase mr-1">Format:</span>
              <button
                type="button"
                onClick={() => changeAspect('16:9')}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 transition-all ${
                  aspect === '16:9' ? 'bg-indigo-600 text-white shadow' : 'bg-neutral-800 text-neutral-400 hover:text-white'
                }`}
              >
                <Monitor className="w-3.5 h-3.5" />
                <span>16:9 YouTube</span>
              </button>
              <button
                type="button"
                onClick={() => changeAspect('9:16')}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 transition-all ${
                  aspect === '9:16' ? 'bg-indigo-600 text-white shadow' : 'bg-neutral-800 text-neutral-400 hover:text-white'
                }`}
              >
                <Smartphone className="w-3.5 h-3.5" />
                <span>9:16 Shorts</span>
              </button>
            </div>

            <div className="flex items-center space-x-2">
              <button
                type="button"
                onClick={handleSplitAtPlayhead}
                disabled={splitting || playheadSceneIdx < 0}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 bg-neutral-800 border border-neutral-700 text-neutral-200 hover:text-white disabled:opacity-40"
                title="Cut the scene under the playhead into two scenes"
              >
                {splitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Scissors className="w-3.5 h-3.5 text-amber-400" />}
                <span>Split at Playhead</span>
              </button>
              <button
                type="button"
                onClick={() => setShowSubtitles((prev) => !prev)}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 border transition-all ${
                  showSubtitles
                    ? 'bg-purple-950 border-purple-600 text-purple-200'
                    : 'bg-neutral-800 border-neutral-700 text-neutral-400 hover:text-white'
                }`}
              >
                {showSubtitles ? <Eye className="w-3.5 h-3.5 text-purple-400" /> : <EyeOff className="w-3.5 h-3.5" />}
                <span>Subtitles EN + HI: {showSubtitles ? 'On' : 'Off'}</span>
              </button>
              <button
                type="button"
                onClick={handleAutoFx}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 bg-neutral-800 border border-neutral-700 text-neutral-200 hover:text-amber-300 hover:border-amber-700 transition-all"
                title="Detect each scene's mood from its narration and auto-pick fitting camera move + FX + transition"
              >
                <Wand2 className="w-3.5 h-3.5 text-amber-400" />
                <span>Auto FX (mood)</span>
              </button>
              <select
                value={scenes.length && scenes.every((s) => (s.visualEffect || 'none') === scenes[0].visualEffect || 'none') ? scenes[0].visualEffect || 'none' : ''}
                onChange={(e) => { if (e.target.value) { applyFieldToAllScenes('visualEffect', e.target.value); localStorage.setItem('studio-default-vfx', e.target.value); } }}
                className="px-2 py-1.5 rounded-xl text-xs font-semibold bg-neutral-800 border border-neutral-700 text-neutral-200 focus:outline-none focus:border-pink-500 max-w-[150px]"
                title="Pick a Visual FX — applies to EVERY scene now AND becomes the default for new scenes"
              >
                <option value="" disabled>FX → all scenes</option>
                <option value="none">None (clean art)</option>
                <optgroup label="Cinematic">
                  <option value="vignette">Dark Vignette</option>
                  <option value="letterbox">Letterbox Bars</option>
                  <option value="focus-blur">Depth of Field</option>
                  <option value="film-grain">Film Grain</option>
                </optgroup>
                <optgroup label="Action / Impact">
                  <option value="speed-lines">Manga Speed Lines</option>
                  <option value="flash">Impact Flash</option>
                  <option value="bloom">Vivid Glow</option>
                </optgroup>
                <optgroup label="Color / Tone">
                  <option value="sepia">Sepia (Flashback)</option>
                  <option value="noir">Noir (B&W)</option>
                  <option value="high-contrast">High Contrast</option>
                  <option value="color-wash-warm">Warm Tint</option>
                  <option value="color-wash-cool">Cool Tint</option>
                </optgroup>
                <optgroup label="Atmosphere">
                  <option value="rain">Rain</option>
                  <option value="particles">Floating Particles</option>
                  <option value="manga-tone">Manga Screentone</option>
                </optgroup>
              </select>
              <select
                value={scenes.length && scenes.every((s) => (s.effects || 'none') === scenes[0].effects || 'none') ? scenes[0].effects || 'none' : ''}
                onChange={(e) => { if (e.target.value) applyFieldToAllScenes('effects', e.target.value); }}
                className="px-2 py-1.5 rounded-xl text-xs font-semibold bg-neutral-800 border border-neutral-700 text-neutral-200 focus:outline-none focus:border-pink-500 max-w-[130px]"
                title="Pick a Camera FX (motion) and it applies to EVERY scene at once"
              >
                <option value="" disabled>Cam FX → all</option>
                <option value="none">None</option>
                <option value="shake">Shake</option>
                <option value="pulse">Pulse</option>
                <option value="zoom-pulse">Zoom Pulse</option>
                <option value="heartbeat">Heartbeat</option>
                <option value="float">Float</option>
                <option value="breathe">Slow Breathe</option>
              </select>
              <button
                type="button"
                onClick={handleRemoveAudioless}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 bg-neutral-800 border border-neutral-700 text-neutral-200 hover:text-rose-300 hover:border-rose-700 transition-all"
                title="Delete scenes that have no voice audio — silent scenes won't appear in the video"
              >
                <Trash2 className="w-3.5 h-3.5 text-rose-400" />
                <span>Remove no-audio scenes{scenes.length ? ` (${scenes.filter((s) => !s.audio?.objectKey).length})` : ''}</span>
              </button>
              <input
                ref={bgmInputRef}
                type="file"
                accept="audio/*"
                className="hidden"
                onChange={(e) => handleBgmUpload(e.target.files?.[0])}
              />
              <button
                type="button"
                onClick={() => bgmInputRef.current?.click()}
                disabled={bgmUploading}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center space-x-1.5 border transition-all ${
                  bgmCfg?.url
                    ? 'bg-emerald-950 border-emerald-600 text-emerald-200'
                    : 'bg-neutral-800 border-neutral-700 text-neutral-200 hover:text-white'
                }`}
                title="One background music track for ALL series/chapters — loops under narration in preview, export and render"
              >
                {bgmUploading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Music className="w-3.5 h-3.5 text-emerald-400" />}
                <span>{bgmCfg?.url ? (bgmCfg.fileName || 'Music').slice(0, 18) : 'Add Music'}</span>
              </button>
              {bgmCfg?.url && (
                <>
                  <input
                    type="range"
                    min={0}
                    max={0.5}
                    step={0.01}
                    value={bgmCfg.volume ?? 0.15}
                    onChange={(e) => handleBgmVolume(parseFloat(e.target.value))}
                    className="w-20 accent-emerald-500"
                    title={`Music volume ${Math.round((bgmCfg.volume ?? 0.15) * 100)}%`}
                  />
                  <button
                    type="button"
                    onClick={handleBgmRemove}
                    className="px-2 py-1.5 rounded-xl text-xs bg-neutral-800 border border-neutral-700 text-neutral-400 hover:text-rose-300 hover:border-rose-700"
                    title="Remove music (applies to all series)"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </>
              )}
            </div>
          </div>

          {/* Canvas preview — frame-accurate, matches the exported video */}
          <div className="flex-1 flex items-center justify-center p-4 min-h-[420px]">
            <div
              className="relative bg-black rounded-xl overflow-hidden shadow-2xl border border-neutral-800"
              style={aspect === '16:9' ? { width: '100%', aspectRatio: '16 / 9' } : { height: '64vh', aspectRatio: '9 / 16' }}
            >
              <VideoPreview
                player={player}
                scenes={videoProps.scenes}
                aspect={aspect}
                showSubtitles={videoProps.showSubtitles}
                bgm={videoProps.bgm}
                masterAudioUrl={chapter?.masterAudio?.url}
              />
              {videoProps.scenes.length === 0 && (
                <div className="absolute inset-0 flex flex-col items-center justify-center text-neutral-500 text-sm space-y-2 pointer-events-none">
                  <Layers className="w-10 h-10 text-neutral-700" />
                  <span>Add pages to start building the video</span>
                </div>
              )}
            </div>
          </div>

          {/* Timeline track — block widths are proportional to scene duration */}
          <div className="bg-neutral-900 border-t border-neutral-800 px-4 py-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold text-neutral-400 uppercase flex items-center space-x-1.5">
                <Timer className="w-3.5 h-3.5" />
                <span>
                  Timeline • {(playheadFrame / FPS).toFixed(1)}s / {totalSeconds.toFixed(1)}s
                </span>
              </span>
              <input
                type="range"
                min={4}
                max={60}
                value={pxPerSecond}
                onChange={(e) => setPxPerSecond(Number(e.target.value))}
                className="w-28 accent-indigo-500"
                title="Timeline zoom"
              />
            </div>
            <div className="overflow-x-auto pb-1">
              <div
                className="relative h-16"
                style={{ width: Math.max(totalSeconds * pxPerSecond, 200) }}
                onClick={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  const f = Math.round(((e.clientX - rect.left) / pxPerSecond) * FPS);
                  const clamped = Math.max(0, Math.min(timeline.durationInFrames - 1, f));
                  player.seekTo(clamped);
                  setPlayheadFrame(clamped);
                }}
              >
                {videoProps.scenes.map((vs, i) => {
                  const scene = scenes.find((s) => s._id === vs.id);
                  const isCurrent = activeScene?._id === vs.id;
                  return (
                    <div
                      key={vs.id}
                      onClick={() => setActiveSceneId(vs.id)}
                      className={`absolute top-0 h-full rounded-lg border overflow-hidden cursor-pointer ${
                        isCurrent ? 'border-indigo-400 ring-1 ring-indigo-400/60' : 'border-neutral-700 hover:border-neutral-500'
                      }`}
                      style={{
                        left: (timeline.starts[i] / FPS) * pxPerSecond,
                        width: Math.max(8, (vs.durationInFrames / FPS) * pxPerSecond - 2),
                        backgroundImage: `url("${vs.src}")`,
                        backgroundSize: 'cover',
                        backgroundPosition: 'top',
                      }}
                      title={`${scene?.title} • ${(vs.durationInFrames / FPS).toFixed(1)}s`}
                    >
                      <div className="absolute inset-0 bg-black/45" />
                      <span className="relative text-[10px] font-bold text-white px-1.5 truncate block">
                        {i + 1}. {scene?.title}
                      </span>
                      {vs.transition !== 'none' && i > 0 && (
                        <span className="absolute bottom-0.5 left-1 text-[8px] bg-purple-600/90 text-white px-1 rounded">
                          {vs.transition}
                        </span>
                      )}
                    </div>
                  );
                })}
                <div
                  className="absolute top-0 h-full w-0.5 bg-amber-400 pointer-events-none z-10"
                  style={{ left: (playheadFrame / FPS) * pxPerSecond }}
                />
              </div>
            </div>
          </div>
        </div>

        {/* Right: Scene Inspector */}
        <div className="xl:col-span-3 bg-neutral-900 border-l border-neutral-800 p-4 overflow-y-auto space-y-5">
          {!activeScene ? (
            <div className="text-xs text-neutral-500 text-center py-10">Select a scene to edit its camera and effects.</div>
          ) : (
            <>
              <div className="flex items-center justify-between">
                <input
                  value={activeScene.title || ''}
                  onChange={(e) => handleUpdateActiveScene('title', e.target.value)}
                  className="flex-1 bg-transparent text-sm font-bold text-white focus:outline-none border-b border-transparent focus:border-indigo-500 mr-2"
                />
                <button
                  type="button"
                  onClick={() => confirm('Delete this scene?') && deleteScenes([activeScene._id])}
                  className="p-1.5 rounded-lg text-neutral-400 hover:text-red-400 hover:bg-neutral-800"
                  title="Delete scene"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>

              {/* Camera: which part of the page is visible and how much */}
              <section>
                <div className="flex items-center justify-between mb-2">
                  <h4 className="text-xs font-semibold text-neutral-300 uppercase tracking-wider">Scene Image</h4>
                  <div className="flex bg-neutral-950 rounded-lg p-0.5 border border-neutral-800">
                    <button
                      type="button"
                      onClick={() => setInspectorTab('camera')}
                      className={`px-2.5 py-1 rounded-md text-[11px] font-bold flex items-center space-x-1 ${
                        inspectorTab === 'camera' ? 'bg-indigo-600 text-white' : 'text-neutral-400 hover:text-white'
                      }`}
                    >
                      <Video className="w-3 h-3" />
                      <span>Camera</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setInspectorTab('remove')}
                      className={`px-2.5 py-1 rounded-md text-[11px] font-bold flex items-center space-x-1 ${
                        inspectorTab === 'remove' ? 'bg-red-600 text-white' : 'text-neutral-400 hover:text-white'
                      }`}
                    >
                      <Eraser className="w-3 h-3" />
                      <span>Remove Parts{activeCleanupCount > 0 ? ` (${activeCleanupCount})` : ''}</span>
                    </button>
                  </div>
                </div>
                {activeCamera && inspectorTab === 'camera' ? (
                  <CameraEditor
                    src={activeScene.image}
                    imageWidth={effectiveImageWidth(activeScene)}
                    imageHeight={effectiveImageHeight(activeScene)}
                    cropX={activeScene.cropX}
                    segments={keptSegments(activeScene.cuts)}
                    hideBoxes={normalizeHideBoxes(activeScene.hideBoxes)}
                    aspect={aspect}
                    camera={activeCamera}
                    liveKeyframe={liveKeyframe}
                    onChange={(cam) => handleUpdateActiveScene('camera', cam)}
                    totalScenes={scenes.length}
                    onApplyPresetToAll={applyPresetToAllScenes}
                  />
                ) : activeCamera ? (
                  <SceneCleanupEditor
                    src={activeScene.image}
                    analysisSrc={toVideoSrc(activeScene.image)}
                    imageWidth={activeScene.imageWidth}
                    imageHeight={activeScene.imageHeight}
                    cuts={activeScene.cuts || []}
                    cropX={activeScene.cropX}
                    hideBoxes={activeScene.hideBoxes || []}
                    onChange={({ cuts, cropX, hideBoxes }) => patchScene(activeScene._id, { cuts, cropX, hideBoxes })}
                    onRefitDuration={() => {
                      const effH = effectiveImageHeight(activeScene);
                      patchScene(activeScene._id, {
                        duration: defaultDurationSeconds(aspect, effectiveImageWidth(activeScene), effH),
                        camera: defaultCamera(aspect, effectiveImageWidth(activeScene), effH),
                      });
                    }}
                  />
                ) : null}
                {activeCamera && inspectorTab === 'remove' && (
                  <button
                    type="button"
                    onClick={() => autoCutBlankGapsAll()}
                    disabled={!!autoCutProgress}
                    className="mt-3 w-full px-3 py-2 bg-indigo-600/20 hover:bg-indigo-600/30 border border-indigo-500/50 rounded-lg text-[11px] font-semibold text-indigo-300 flex items-center justify-center space-x-1.5 disabled:opacity-50"
                  >
                    {autoCutProgress ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Wand2 className="w-3.5 h-3.5" />}
                    <span>
                      {autoCutProgress
                        ? `Auto-cutting… ${autoCutProgress.done}/${autoCutProgress.total} pages`
                        : `Auto-cut blank gaps on all ${scenes.length} scenes`}
                    </span>
                  </button>
                )}
                {!activeCamera && (
                  <div className="text-xs text-neutral-500 flex items-center space-x-2">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Measuring image…</span>
                  </div>
                )}
              </section>

              <section className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">Duration (s){applyAllBtn('duration', activeScene.duration || 5)}</label>
                  <input
                    type="number"
                    min="0.5"
                    max="300"
                    step="0.5"
                    value={activeScene.duration || 5}
                    onChange={(e) => handleUpdateActiveScene('duration', Math.max(0.5, Number(e.target.value)))}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-sm text-white focus:outline-none focus:border-indigo-500 font-mono"
                  />
                  {activeScene.audio?.duration > 0 && (
                    <button
                      type="button"
                      onClick={() => handleUpdateActiveScene('duration', Math.ceil(activeScene.audio.duration * 2) / 2)}
                      className="mt-1 text-[10px] text-indigo-400 hover:text-indigo-300"
                    >
                      Fit to audio ({activeScene.audio.duration}s)
                    </button>
                  )}
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">
                    Style Presets
                    {lastStylePreset && scenes.length > 1 && (
                      <button
                        type="button"
                        onClick={() => applyStylePreset(lastStylePreset, true)}
                        className="ml-1.5 text-neutral-500 hover:text-indigo-400 transition-colors align-middle"
                        title={`Apply "${lastStylePreset}" to every scene`}
                      >
                        <Layers className="w-3 h-3 inline" /> all
                      </button>
                    )}
                  </label>
                  <div className="grid grid-cols-3 gap-1 mb-1">
                    {STYLE_PRESETS.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => applyStylePreset(p.id, false)}
                        title={`${p.camera} camera + ${p.effects}/${p.visual} fx + ${p.transition} transition — preview on this scene`}
                        className={`px-1 py-1.5 rounded-lg text-[10px] font-semibold transition-colors ${
                          lastStylePreset === p.id
                            ? 'bg-indigo-600 text-white'
                            : 'bg-neutral-800 text-neutral-300 hover:bg-neutral-700 hover:text-white'
                        }`}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">Transition In{applyAllBtn('transition', activeScene.transition === 'dissolve' ? 'fade' : activeScene.transition || 'none')}</label>
                  <select
                    value={activeScene.transition === 'dissolve' ? 'fade' : activeScene.transition || 'none'}
                    onChange={(e) => handleUpdateActiveScene('transition', e.target.value)}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                  >
                    {TRANSITION_OPTIONS.map((t) => (
                      <option key={t.id} value={t.id}>{t.label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">Camera FX{applyAllBtn('effects', cameraFxValue)}</label>
                  <select
                    value={cameraFxValue}
                    onChange={(e) => handleUpdateActiveScene('effects', e.target.value)}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                  >
                    <option value="none">None</option>
                    <optgroup label="Action">
                      <option value="shake">Impact Shake</option>
                      <option value="pulse">Breathing Pulse</option>
                      <option value="heartbeat">Heartbeat</option>
                      <option value="zoom-pulse">Zoom Pulse</option>
                    </optgroup>
                    <optgroup label="Mood">
                      <option value="float">Gentle Float</option>
                      <option value="breathe">Slow Breathe</option>
                    </optgroup>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">Visual FX{applyAllBtn('visualEffect', activeScene.visualEffect || 'none')}</label>
                  <select
                    value={activeScene.visualEffect || 'none'}
                    onChange={(e) => handleUpdateActiveScene('visualEffect', e.target.value)}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                  >
                    <option value="none">None (clean art)</option>
                    <optgroup label="Cinematic">
                      <option value="vignette">Dark Vignette</option>
                      <option value="letterbox">Letterbox Bars</option>
                      <option value="focus-blur">Depth of Field</option>
                      <option value="film-grain">Film Grain</option>
                    </optgroup>
                    <optgroup label="Action / Impact">
                      <option value="speed-lines">Manga Speed Lines</option>
                      <option value="flash">Impact Flash</option>
                      <option value="bloom">Vivid Glow</option>
                    </optgroup>
                    <optgroup label="Color / Tone">
                      <option value="sepia">Sepia (Flashback)</option>
                      <option value="noir">Noir (B&W)</option>
                      <option value="high-contrast">High Contrast</option>
                      <option value="color-wash-warm">Warm Tint</option>
                      <option value="color-wash-cool">Cool Tint</option>
                    </optgroup>
                    <optgroup label="Atmosphere">
                      <option value="rain">Rain</option>
                      <option value="particles">Floating Particles</option>
                      <option value="manga-tone">Manga Screentone</option>
                    </optgroup>
                  </select>
                </div>
              </section>

              <section className="space-y-3">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-[11px] font-semibold text-neutral-400 uppercase">Narration — English</label>
                    {activeScene.narration && (
                      <span className="text-[10px] text-neutral-500">{activeScene.narration.length} chars</span>
                    )}
                  </div>
                  <textarea
                    value={activeScene.narration || ''}
                    onChange={(e) => handleUpdateActiveScene('narration', e.target.value)}
                    rows={4}
                    placeholder="What the narrator explains during this scene…"
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-indigo-500 placeholder:text-neutral-600 select-text"
                  />
                </div>
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-[11px] font-semibold text-neutral-400 uppercase">Narration — हिन्दी (Hindi)</label>
                    <div className="flex items-center space-x-2">
                      <button
                        type="button"
                        onClick={handleGenerateStory}
                        disabled={generatingStory}
                        className="text-[10px] text-indigo-400 hover:text-indigo-300 disabled:opacity-40 flex items-center space-x-1"
                        title="Write this scene's Hindi narration with AI (Ollama/Gemini) from the page's text"
                      >
                        {generatingStory ? (
                          <Loader2 className="w-3 h-3 animate-spin" />
                        ) : (
                          <Sparkles className="w-3 h-3" />
                        )}
                        <span>AI story</span>
                      </button>
                      <button
                        type="button"
                        onClick={handleTranslateToHindi}
                        disabled={translating || !activeScene.narration?.trim() || !canTranslate}
                        className="text-[10px] text-indigo-400 hover:text-indigo-300 disabled:opacity-40 flex items-center space-x-1"
                        title={canTranslate ? 'Translate the English narration to Hindi' : 'No AI provider configured — see /settings'}
                      >
                        {translating ? <Loader2 className="w-3 h-3 animate-spin" /> : <Languages className="w-3 h-3" />}
                        <span>Translate EN → HI</span>
                      </button>
                    </div>
                  </div>
                  <textarea
                    value={activeScene.narrationHi || ''}
                    onChange={(e) => handleUpdateActiveScene('narrationHi', e.target.value)}
                    rows={4}
                    placeholder="हिन्दी कथन / Hindi narration…"
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-xs text-amber-100 focus:outline-none focus:border-indigo-500 placeholder:text-neutral-600 select-text"
                  />
                </div>
              </section>

              {/* Audio Upload & Microphone Voiceover */}
              <section>
                <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">Scene Audio (Voiceover)</label>
                <div className="flex items-center space-x-2 mb-2">
                  <button
                    type="button"
                    onClick={handleGenerateVoice}
                    disabled={
                      generatingVoice ||
                      !storyDone ||
                      !kokoroAvailable ||
                      !(ttsLang === 'hi' ? activeScene.narrationHi : activeScene.narration)?.trim()
                    }
                    className="bg-indigo-600 hover:bg-indigo-500 disabled:hover:bg-indigo-600 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center space-x-2 transition-colors disabled:opacity-40 flex-shrink-0"
                    title={
                      !storyDone
                        ? 'Add scenes with Hindi story first'
                        : !kokoroAvailable
                        ? 'Kokoro TTS container not reachable — run docker compose up -d'
                        : `Speak the ${ttsLang === 'hi' ? 'Hindi' : 'English'} narration with Kokoro`
                    }
                  >
                    {generatingVoice ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Volume2 className="w-3.5 h-3.5" />
                    )}
                    <span>{generatingVoice ? 'Generating…' : 'Generate Voice'}</span>
                  </button>
                  <select
                    value={ttsLang}
                    onChange={(e) => changeTtsLang(e.target.value === 'hi' ? 'hi' : 'en')}
                    className="w-14 flex-shrink-0 bg-neutral-950 border border-neutral-800 rounded-lg px-1.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                    title="Narration language to speak"
                  >
                    <option value="en">EN</option>
                    <option value="hi">HI</option>
                  </select>
                  <select
                    value={ttsVoice}
                    onChange={(e) => changeTtsVoice(e.target.value)}
                    className="flex-1 min-w-0 bg-neutral-950 border border-neutral-800 rounded-lg px-2 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                    title="Kokoro voice"
                  >
                    <option value="">Auto ({ttsLang === 'hi' ? 'hf_alpha' : 'af_heart'})</option>
                    {kokoroVoices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  type="file"
                  accept="audio/*"
                  onChange={handleAudioUpload}
                  className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-2.5 py-1.5 text-xs text-neutral-300 file:mr-3 file:py-1 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-indigo-600 file:text-white cursor-pointer mb-2"
                />
                <div className="flex items-center space-x-3">
                  {isRecording ? (
                    <button
                      type="button"
                      onClick={stopRecording}
                      className="bg-red-600 hover:bg-red-700 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center space-x-2 animate-pulse"
                    >
                      <div className="w-2.5 h-2.5 bg-white rounded-full" />
                      <span>Stop Recording</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={startRecording}
                      disabled={uploadingAudio}
                      className="bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center space-x-2"
                    >
                      <Mic className="w-3.5 h-3.5" />
                      <span>Record Voiceover</span>
                    </button>
                  )}
                  {uploadingAudio && <span className="text-xs text-neutral-400">Uploading audio...</span>}
                </div>
                {(activeScene.audio?.url || activeScene.audio?.cloudinaryUrl) && (
                  <div className="mt-2 flex items-center space-x-2 text-xs text-emerald-400 bg-emerald-950/40 p-2 rounded-lg border border-emerald-900/50">
                    <Volume2 className="w-4 h-4" />
                    <span>
                      Audio attached: {activeScene.audio.format} ({activeScene.audio.duration}s)
                    </span>
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </div>


      {storyEditorOpen && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-neutral-900 border border-neutral-700 rounded-2xl shadow-2xl w-full max-w-3xl max-h-[94vh] flex flex-col overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-neutral-800">
              <div>
                <h2 className="text-sm font-bold text-white">Edit chapter story</h2>
                <p className="text-[11px] text-neutral-400">
                  AI can make mistakes — fix names, events and wording here. Each page&apos;s text is what the narrator will say.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setStoryEditorOpen(false)}
                className="text-neutral-400 hover:text-white text-lg leading-none px-2"
                title="Close without saving"
              >
                ✕
              </button>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
              <div>
                <label className="block text-[11px] font-semibold text-neutral-400 uppercase mb-1">
                  Chapter recap — remembered by the next chapters
                </label>
                <textarea
                  value={recapDraft}
                  onChange={(e) => setRecapDraft(e.target.value)}
                  rows={3}
                  placeholder="कहानी का सारांश…"
                  className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-xs text-amber-100 focus:outline-none focus:border-indigo-500 select-text"
                />
              </div>

              {pages.map((p) => {
                const text = storyDrafts[p._id] ?? p.aiStory ?? '';
                const words = countWords(text);
                return (
                  <div key={p._id}>
                    <div className="flex items-center justify-between mb-1">
                      <label className="text-[11px] font-semibold text-neutral-400 uppercase">Page {p.order}</label>
                      <span className="text-[10px] text-neutral-500">
                        {words} words • ~{words ? narrationSeconds(text).toFixed(1) : 0}s of voice
                        {text !== (p.aiStory || '') ? ' • edited' : ''}
                      </span>
                    </div>
                    <textarea
                      value={text}
                      onChange={(e) => setStoryDrafts((d) => ({ ...d, [p._id]: e.target.value }))}
                      rows={4}
                      placeholder="इस पेज की कहानी…"
                      className="w-full bg-neutral-950 border border-neutral-800 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-indigo-500 placeholder:text-neutral-600 select-text"
                    />
                  </div>
                );
              })}
            </div>

            <div className="flex items-center justify-between gap-3 px-4 py-3 border-t border-neutral-800">
              <label className="flex items-center gap-2 text-[11px] text-neutral-300 select-none">
                <input
                  type="checkbox"
                  checked={applyStoryToScenes}
                  onChange={(e) => setApplyStoryToScenes(e.target.checked)}
                  disabled={scenes.length === 0}
                  className="accent-indigo-500"
                />
                Also update scenes already added to the video
              </label>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setStoryEditorOpen(false)}
                  className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white px-4 py-2 rounded-xl text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={saveStoryEdits}
                  disabled={savingStory}
                  className="bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white px-4 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 shadow disabled:opacity-50"
                >
                  {savingStory ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                  <span>Save story</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {showExportPreview && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-neutral-900 border border-neutral-700 rounded-2xl shadow-2xl w-full max-w-4xl max-h-[94vh] flex flex-col overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-neutral-800">
              <div>
                <h2 className="text-sm font-bold text-white">Preview before export</h2>
                <p className="text-[11px] text-neutral-400">
                  {scenes.length} scenes • {totalSeconds.toFixed(1)}s • {frameSize.width}×{frameSize.height} @ {FPS}fps — this is exactly what the MP4 will contain
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  exportPlayer.pause();
                  setShowExportPreview(false);
                }}
                className="text-neutral-400 hover:text-white text-lg leading-none px-2"
                title="Close preview"
              >
                ✕
              </button>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto p-4 grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_240px] gap-4">
              <div className="flex justify-center">
                <div
                  className="relative bg-black rounded-xl overflow-hidden border border-neutral-800"
                  style={aspect === '16:9' ? { width: '100%', aspectRatio: '16 / 9' } : { height: '62vh', aspectRatio: '9 / 16' }}
                >
                  <VideoPreview
                    player={exportPlayer}
                    scenes={videoProps.scenes}
                    aspect={aspect}
                    showSubtitles={videoProps.showSubtitles}
                    bgm={videoProps.bgm}
                    masterAudioUrl={chapter?.masterAudio?.url}
                  />
                </div>
              </div>

              <div className="space-y-2 text-[11px]">
                {(() => {
                  const noNarration = scenes.filter((x) => !(x.narrationHi || x.narration || '').trim()).length;
                  const noAudio = scenes.filter((x) => (x.narrationHi || x.narration || '').trim() && !x.audio?.url).length;
                  const clipped = scenes.filter((x) => x.audio?.url && x.audio.duration > (x.duration || 0) + 0.2).length;
                  const hasAudio = scenes.filter((x) => x.audio?.url).length;
                  const row = (ok: boolean, text: string) => (
                    <div
                      className={`rounded-lg border px-2.5 py-1.5 ${ok ? 'border-emerald-800/70 bg-emerald-950/40 text-emerald-300' : 'border-amber-700/60 bg-amber-950/40 text-amber-300'}`}
                    >
                      {ok ? '✓' : '⚠'} {text}
                    </div>
                  );
                  return (
                    <>
                      {row(scenes.length > 0, `${scenes.length} scenes, ${totalSeconds.toFixed(1)}s total`)}
                      {row(noNarration === 0, noNarration === 0 ? 'Every scene has narration' : `${noNarration} scene(s) have no narration text`)}
                      {row(noAudio === 0, noAudio === 0 ? `${hasAudio} scene(s) have voice` : `${noAudio} scene(s) have text but no voice yet — they will play silent`)}
                      {row(clipped === 0, clipped === 0 ? 'No voice is cut off' : `${clipped} scene(s) are shorter than their voice — use "Fit to audio"`)}
                      {row(showSubtitles, showSubtitles ? 'Subtitles (EN + HI) are on' : 'Subtitles are off')}
                    </>
                  );
                })()}
                <p className="text-neutral-500 leading-snug pt-1">
                  Press play to watch the full video with voice. Click the video to pause. Rendering happens in your browser and can take a few minutes.
                </p>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-neutral-800">
              <button
                type="button"
                onClick={() => {
                  exportPlayer.pause();
                  setShowExportPreview(false);
                }}
                className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white px-4 py-2 rounded-xl text-xs font-semibold"
              >
                Back to editing
              </button>
              <button
                type="button"
                disabled={scenes.length === 0}
                onClick={() => {
                  exportPlayer.pause();
                  setShowExportPreview(false);
                  handleExportVideo();
                }}
                className="bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white px-4 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 shadow disabled:opacity-50"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Looks good — Export MP4</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {showPublishPanel && (
        <MultiPlatformPublishPanel
          chapterId={chapterId}
          chapterTitle={chapter?.title}
          scenes={scenes}
          aspect={aspect}
          showSubtitles={showSubtitles}
          onClose={() => setShowPublishPanel(false)}
        />
      )}
    </div>
  );
}
