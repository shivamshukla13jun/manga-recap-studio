'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState, use } from 'react';
import Link from 'next/link';
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Mic,
  Square,
  Volume2,
  Check,
  RotateCcw,
  Loader2,
} from 'lucide-react';

export const dynamic = 'force-dynamic';

interface PageGroup {
  pageId: string;
  pageNumber: number;
  pageTitle: string;
  scenes: any[];
}

export default function TeleprompterPage({ params }: { params: Promise<{ id: string }> }) {
  const { id: chapterId } = use(params);

  const [chapter, setChapter] = useState<any>(null);
  const [scenes, setScenes] = useState<any[]>([]);
  const [pages, setPages] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedPageId, setSelectedPageId] = useState<string>('');
  const [sceneIdx, setSceneIdx] = useState(0); // index within the selected page's scenes

  // Recording state
  const [recording, setRecording] = useState(false);
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [recordedUrl, setRecordedUrl] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [micError, setMicError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState('');
  const [savedSceneIds, setSavedSceneIds] = useState<Set<string>>(new Set());

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startTimeRef = useRef(0);

  const [fontSize, setFontSize] = useState(28);

  // Load chapter + scenes + pages
  useEffect(() => {
    (async () => {
      try {
        const [cRes, sRes, pRes] = await Promise.all([
          fetch(`/api/chapters/${chapterId}`),
          fetch(`/api/scenes?chapterId=${chapterId}`),
          fetch(`/api/chapters/${chapterId}/pages`),
        ]);
        const cData = await cRes.json();
        const sData = await sRes.json();
        const pData = await pRes.json();
        if (cData.success) setChapter(cData.data);
        if (sData.success) {
          const sorted = (sData.data || []).sort((a: any, b: any) => (a.order || 0) - (b.order || 0));
          setScenes(sorted);
          setSavedSceneIds(new Set(sorted.filter((s: any) => s.audio?.url).map((s: any) => s._id)));
        }
        if (pData.success) setPages((pData.data || []).sort((a: any, b: any) => (a.order || 0) - (b.order || 0)));
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    })();
  }, [chapterId]);

  // Group scenes by pageId → pages with their scenes
  const pageGroups: PageGroup[] = useMemo(() => {
    const map = new Map<string, PageGroup>();
    // Create groups from pages (pages that have scenes)
    for (const scene of scenes) {
      const pid = scene.pageId || 'unknown';
      if (!map.has(pid)) {
        const page = pages.find((p) => p._id === pid);
        map.set(pid, {
          pageId: pid,
          pageNumber: page?.order || 0,
          pageTitle: page ? `Page ${page.order}` : scene.title?.split(' - ')[0] || `Page ${scene.order || 0}`,
          scenes: [],
        });
      }
      map.get(pid)!.scenes.push(scene);
    }
    // Sort groups by page order, scenes within each group by order
    return Array.from(map.values())
      .sort((a, b) => a.pageNumber - b.pageNumber)
      .map((g) => ({ ...g, scenes: g.scenes.sort((a: any, b: any) => (a.order || 0) - (b.order || 0)) }));
  }, [scenes, pages]);

  // Auto-select first page with unsaved scenes on load
  useEffect(() => {
    if (pageGroups.length && !selectedPageId) {
      const first = pageGroups.find((g) => g.scenes.some((s) => !savedSceneIds.has(s._id)));
      setSelectedPageId(first?.pageId || pageGroups[0].pageId);
      setSceneIdx(0);
    }
  }, [pageGroups, selectedPageId, savedSceneIds]);

  const selectedPage = pageGroups.find((g) => g.pageId === selectedPageId);
  const pageScenes = selectedPage?.scenes || [];
  const scene = pageScenes[sceneIdx];
  const narration = scene?.narrationHi || scene?.narration || '';
  const isSaved = scene?._id ? savedSceneIds.has(scene._id) : false;
  const totalScenes = scenes.length;

  // --- Recording ---

  const startRecording = useCallback(async () => {
    setMicError('');
    setSaveMsg('');
    setRecordedBlob(null);
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    setRecordedUrl(null);
    chunksRef.current = [];

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mr = new MediaRecorder(stream, {
        mimeType: MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm',
      });
      mediaRecorderRef.current = mr;
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: mr.mimeType });
        setRecordedBlob(blob);
        setRecordedUrl(URL.createObjectURL(blob));
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      };
      mr.start(250);
      setRecording(true);
      startTimeRef.current = Date.now();
      setElapsed(0);
      timerRef.current = setInterval(() => setElapsed(Date.now() - startTimeRef.current), 200);
    } catch (e: any) {
      setMicError(e?.message || 'Microphone access denied');
    }
  }, [recordedUrl]);

  const stopRecording = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; }
    setRecording(false);
  }, []);

  const discardRecording = useCallback(() => {
    setRecordedBlob(null);
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    setRecordedUrl(null);
    setSaveMsg('');
  }, [recordedUrl]);

  const clearRecordingState = useCallback(() => {
    setRecordedBlob(null);
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    setRecordedUrl(null);
    setSaveMsg('');
  }, [recordedUrl]);

  const saveRecording = useCallback(async () => {
    if (!recordedBlob || !scene?._id || saving) return;
    setSaving(true);
    setSaveMsg('');
    try {
      const fd = new FormData();
      fd.append('audio', recordedBlob, 'recording.webm');
      const res = await fetch(`/api/scenes/${scene._id}/voice-upload`, { method: 'POST', body: fd });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Save failed');
      setSavedSceneIds((prev) => new Set(prev).add(scene._id));
      setSaveMsg(`Voice saved for scene ${sceneIdx + 1}`);
      setRecordedBlob(null);
      if (recordedUrl) URL.revokeObjectURL(recordedUrl);
      setRecordedUrl(null);
      setScenes((prev) => prev.map((s) =>
        s._id === scene._id ? { ...s, audio: data.data.audio, duration: data.data.duration } : s
      ));
      // Auto-advance to next unsaved scene in this page, then next page
      setTimeout(() => {
        const nextInPage = pageScenes.findIndex((s, i) => i > sceneIdx && !savedSceneIds.has(s._id));
        if (nextInPage >= 0) {
          setSceneIdx(nextInPage);
        } else {
          // Go to next page with unsaved scenes
          const curPageIdx = pageGroups.findIndex((g) => g.pageId === selectedPageId);
          for (let i = curPageIdx + 1; i < pageGroups.length; i++) {
            const unsaved = pageGroups[i].scenes.findIndex((s) => !savedSceneIds.has(s._id));
            if (unsaved >= 0) {
              setSelectedPageId(pageGroups[i].pageId);
              setSceneIdx(unsaved);
              return;
            }
          }
        }
      }, 800);
    } catch (e: any) {
      setSaveMsg(e.message || 'Save failed');
    } finally {
      setSaving(false);
    }
  }, [recordedBlob, scene, saving, sceneIdx, pageScenes, savedSceneIds, recordedUrl, pageGroups, selectedPageId]);

  // Scene navigation within page
  const goNextScene = useCallback(() => {
    clearRecordingState();
    setSceneIdx((i) => Math.min(i + 1, pageScenes.length - 1));
  }, [pageScenes.length, clearRecordingState]);

  const goPrevScene = useCallback(() => {
    clearRecordingState();
    setSceneIdx((i) => Math.max(i - 1, 0));
  }, [clearRecordingState]);

  // Page navigation
  const selectPage = useCallback((pageId: string) => {
    clearRecordingState();
    setSelectedPageId(pageId);
    // Jump to first unsaved scene in that page
    const group = pageGroups.find((g) => g.pageId === pageId);
    if (group) {
      const firstUnsaved = group.scenes.findIndex((s) => !savedSceneIds.has(s._id));
      setSceneIdx(firstUnsaved >= 0 ? firstUnsaved : 0);
    }
  }, [clearRecordingState, pageGroups, savedSceneIds]);

  // Keyboard
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'Enter') {
        e.preventDefault();
        goNextScene();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        goPrevScene();
      } else if (e.key === 'Escape') {
        if (recording) stopRecording();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [goNextScene, goPrevScene, recording, stopRecording]);

  // Cleanup
  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
      if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    };
  }, []);

  const formatTime = (ms: number) => {
    const s = Math.floor(ms / 1000);
    return `${Math.floor(s / 60)}:${(s % 60).toString().padStart(2, '0')}`;
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-black flex items-center justify-center">
        <div className="text-white text-lg animate-pulse">Loading…</div>
      </div>
    );
  }

  if (!scenes.length) {
    return (
      <div className="min-h-screen bg-black flex flex-col items-center justify-center gap-4">
        <p className="text-neutral-400 text-lg">No scenes found — add pages to video in Studio first.</p>
        <Link href={`/chapters/${chapterId}/studio`} className="text-indigo-400 hover:text-indigo-300 underline">
          Go to Studio
        </Link>
      </div>
    );
  }

  const allSaved = savedSceneIds.size >= totalScenes;

  return (
    <div className="min-h-screen bg-black text-white flex flex-col select-none">
      {/* Top bar */}
      <header className="flex items-center justify-between px-4 py-2 bg-neutral-950 border-b border-neutral-800 shrink-0">
        <div className="flex items-center gap-3">
          <Link href={`/chapters/${chapterId}/studio`} className="text-neutral-400 hover:text-white transition-colors">
            <ArrowLeft className="w-5 h-5" />
          </Link>
          <div>
            <h1 className="text-sm font-bold text-white">Teleprompter</h1>
            <p className="text-[11px] text-neutral-500">{chapter?.title || 'Chapter'}</p>
          </div>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-[10px] text-emerald-400">{savedSceneIds.size}/{totalScenes} saved</span>
          <div className="flex items-center gap-1">
            <button onClick={() => setFontSize((s) => Math.max(16, s - 4))} className="text-neutral-500 hover:text-white px-1.5 py-1 rounded text-xs">A-</button>
            <span className="text-[10px] text-neutral-600 w-6 text-center">{fontSize}</span>
            <button onClick={() => setFontSize((s) => Math.min(64, s + 4))} className="text-neutral-500 hover:text-white px-1.5 py-1 rounded text-xs">A+</button>
          </div>
        </div>
        {recording && (
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-red-500 animate-pulse" />
            <span className="text-sm font-mono text-red-400">{formatTime(elapsed)}</span>
          </div>
        )}
      </header>

      {/* Page picker — horizontal strip of page thumbnails */}
      <div className="px-4 py-3 bg-neutral-950/90 border-b border-neutral-800 shrink-0">
        <p className="text-[10px] text-neutral-500 uppercase font-bold mb-2">Select a page</p>
        <div className="flex gap-2 overflow-x-auto pb-1">
          {pageGroups.map((group) => {
            const allDone = group.scenes.every((s) => savedSceneIds.has(s._id));
            const active = group.pageId === selectedPageId;
            const firstScene = group.scenes[0];
            const page = pages.find((p) => p._id === group.pageId);
            const thumbSrc = page?.editedUrl || page?.originalUrl || firstScene?.image || '';
            return (
              <button
                key={group.pageId}
                onClick={() => selectPage(group.pageId)}
                className={`flex-shrink-0 rounded-lg border-2 overflow-hidden transition-all w-20 ${
                  active
                    ? 'border-indigo-500 ring-2 ring-indigo-500/40'
                    : allDone
                      ? 'border-emerald-600'
                      : 'border-neutral-800 hover:border-neutral-600'
                }`}
              >
                <div className="w-20 h-24 bg-neutral-900 overflow-hidden">
                  {thumbSrc ? (
                    <img src={thumbSrc} alt={group.pageTitle} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-neutral-600 text-xs">
                      P{group.pageNumber}
                    </div>
                  )}
                </div>
                <div className={`px-1 py-1 text-center text-[10px] font-bold ${
                  active ? 'bg-indigo-600 text-white' : allDone ? 'bg-emerald-900/60 text-emerald-300' : 'bg-neutral-900 text-neutral-400'
                }`}>
                  <div className="flex items-center justify-center gap-1">
                    {allDone && <Check className="w-3 h-3" />}
                    Page {group.pageNumber}
                  </div>
                  <div className="text-[9px] font-normal opacity-70">
                    {group.scenes.length} scene{group.scenes.length !== 1 ? 's' : ''}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Scene picker within selected page */}
      {pageScenes.length > 1 && (
        <div className="px-4 py-2 bg-neutral-900/60 border-b border-neutral-800 shrink-0">
          <div className="flex gap-1.5 overflow-x-auto pb-1">
            {pageScenes.map((s, i) => {
              const saved = savedSceneIds.has(s._id);
              const active = i === sceneIdx;
              const sr = s.sourceRange || { top: 0, bottom: 1 };
              return (
                <button
                  key={s._id}
                  onClick={() => { clearRecordingState(); setSceneIdx(i); }}
                  className={`flex-shrink-0 rounded-md border-2 overflow-hidden transition-all w-12 ${
                    active ? 'border-indigo-400 ring-1 ring-indigo-400/40'
                      : saved ? 'border-emerald-600'
                        : 'border-neutral-800 hover:border-neutral-600'
                  }`}
                >
                  <div className="w-12 h-14 bg-neutral-900 overflow-hidden">
                    {s.image ? (
                      <img src={s.image} alt={`S${i + 1}`} className="w-full" style={{ transform: `translateY(-${sr.top * 100}%)` }} />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-neutral-600 text-[10px]">{i + 1}</div>
                    )}
                  </div>
                  <div className={`px-1 py-0.5 text-center text-[9px] font-bold flex items-center justify-center gap-0.5 ${
                    active ? 'bg-indigo-600 text-white' : saved ? 'bg-emerald-900/60 text-emerald-300' : 'bg-neutral-900 text-neutral-400'
                  }`}>
                    {saved && <Check className="w-2.5 h-2.5" />}
                    S{i + 1}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Main content — scene narration */}
      <div className="flex-1 flex flex-col items-center justify-center px-6 py-8 overflow-auto">
        {/* Scene image */}
        {scene?.image && (
          <div className="mb-6 shrink-0">
            {scene.imageWidth > 0 && scene.imageHeight > 0 &&
             (scene.sourceRange?.top > 0 || scene.sourceRange?.bottom < 1) ? (
              <div
                className="rounded-lg border border-neutral-800 overflow-hidden max-w-sm mx-auto"
                style={{
                  aspectRatio: `${scene.imageWidth} / ${((scene.sourceRange?.bottom ?? 1) - (scene.sourceRange?.top ?? 0)) * scene.imageHeight}`,
                }}
              >
                <img
                  src={scene.image}
                  alt={`Scene ${sceneIdx + 1}`}
                  className="w-full block"
                  style={{ transform: `translateY(-${(scene.sourceRange?.top ?? 0) * 100}%)` }}
                />
              </div>
            ) : (
              <img
                src={scene.image}
                alt={`Scene ${sceneIdx + 1}`}
                className="max-h-52 max-w-sm rounded-lg border border-neutral-800 object-contain"
              />
            )}
          </div>
        )}

        {/* Scene title + status */}
        <div className="text-center mb-6 flex items-center gap-3">
          <span className="inline-block bg-indigo-600/30 text-indigo-300 text-xs font-bold px-3 py-1 rounded-full">
            {selectedPage?.pageTitle} · Scene {sceneIdx + 1} of {pageScenes.length}
          </span>
          {isSaved && (
            <span className="inline-flex items-center gap-0.5 bg-emerald-800/60 text-emerald-300 text-[10px] font-bold px-2 py-0.5 rounded-full">
              <Check className="w-3 h-3" /> Voice saved
            </span>
          )}
        </div>

        {/* Narration */}
        <div className="max-w-4xl w-full text-center leading-relaxed">
          {narration ? (
            <p style={{ fontSize: `${fontSize}px`, lineHeight: 1.8 }} className="text-white font-medium whitespace-pre-wrap">
              {narration}
            </p>
          ) : (
            <p className="text-neutral-600 text-lg italic">No narration for this scene</p>
          )}
        </div>

        {narration && (
          <p className="mt-4 text-[11px] text-neutral-600">
            {narration.split(/\s+/).filter(Boolean).length} words · ~{Math.ceil(narration.split(/\s+/).filter(Boolean).length / 2.5)}s
          </p>
        )}

        {/* Next scene in page preview */}
        {sceneIdx < pageScenes.length - 1 && (
          <div className="mt-8 p-3 bg-neutral-900/60 border border-neutral-800 rounded-xl max-w-2xl w-full">
            <p className="text-[10px] text-neutral-500 uppercase font-bold mb-1">Next — Scene {sceneIdx + 2}</p>
            <p className="text-neutral-400 text-sm line-clamp-2">
              {pageScenes[sceneIdx + 1]?.narrationHi || pageScenes[sceneIdx + 1]?.narration || '(no narration)'}
            </p>
          </div>
        )}
      </div>

      {/* Bottom controls */}
      <footer className="shrink-0 px-4 py-3 bg-neutral-950 border-t border-neutral-800">
        {micError && <div className="text-center text-red-400 text-xs mb-2">{micError}</div>}
        {saveMsg && (
          <div className={`text-center text-xs mb-2 ${saveMsg.includes('Saved') ? 'text-emerald-400' : 'text-red-400'}`}>
            {saveMsg}
          </div>
        )}

        {/* Recorded preview + save */}
        {recordedUrl && !recording && (
          <div className="flex items-center justify-center gap-3 mb-3">
            <Volume2 className="w-4 h-4 text-neutral-500" />
            <audio src={recordedUrl} controls className="h-8" />
            <button
              onClick={saveRecording}
              disabled={saving}
              className="flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold px-4 py-1.5 rounded-lg transition-colors"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
              <span>{saving ? 'Saving…' : `Save Scene ${sceneIdx + 1}`}</span>
            </button>
            <button
              onClick={discardRecording}
              className="flex items-center gap-1.5 bg-neutral-700 hover:bg-neutral-600 text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Re-record</span>
            </button>
          </div>
        )}

        <div className="flex items-center justify-between">
          <button
            onClick={goPrevScene}
            disabled={sceneIdx === 0}
            className="flex items-center gap-1 text-neutral-400 hover:text-white disabled:opacity-30 transition-colors px-3 py-2"
          >
            <ChevronLeft className="w-5 h-5" />
            <span className="text-sm">Prev</span>
          </button>

          <div className="flex items-center gap-3">
            {!recording ? (
              <button
                onClick={startRecording}
                className="flex items-center gap-2 bg-red-600 hover:bg-red-500 text-white font-bold text-sm px-6 py-2.5 rounded-full transition-all shadow-lg shadow-red-600/30"
              >
                <Mic className="w-4 h-4" />
                <span>Record Scene {sceneIdx + 1}</span>
              </button>
            ) : (
              <button
                onClick={stopRecording}
                className="flex items-center gap-2 bg-neutral-700 hover:bg-neutral-600 text-white font-bold text-sm px-6 py-2.5 rounded-full transition-all"
              >
                <Square className="w-4 h-4" />
                <span>Stop</span>
              </button>
            )}
          </div>

          <button
            onClick={goNextScene}
            disabled={sceneIdx >= pageScenes.length - 1}
            className="flex items-center gap-1 text-neutral-400 hover:text-white disabled:opacity-30 transition-colors px-3 py-2"
          >
            <span className="text-sm">Next</span>
            <ChevronRight className="w-5 h-5" />
          </button>
        </div>

        <p className="text-center text-[10px] text-neutral-700 mt-2">
          → / Space / Enter = Next scene · ← = Prev · Esc = Stop recording
        </p>
      </footer>
    </div>
  );
}
