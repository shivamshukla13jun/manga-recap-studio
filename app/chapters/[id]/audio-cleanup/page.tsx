'use client';

import React, { useEffect, useMemo, useState, use } from 'react';
import Link from 'next/link';
import {
  ArrowLeft,
  Loader2,
  Wand2,
  Volume2,
  Save,
  RotateCcw,
  Check,
  Music2,
} from 'lucide-react';

export const dynamic = 'force-dynamic';

type RowState = 'idle' | 'cleaning' | 'ready' | 'saving' | 'saved' | 'error';

export default function AudioCleanupPage({ params }: { params: Promise<{ id: string }> }) {
  const { id: chapterId } = use(params);

  const [chapter, setChapter] = useState<any>(null);
  const [scenes, setScenes] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  // Per-scene: preview blob url + row state
  const [previewUrls, setPreviewUrls] = useState<Record<string, string>>({});
  const [rowState, setRowState] = useState<Record<string, RowState>>({});
  const [rowErr, setRowErr] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState('');
  const [restoring, setRestoring] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [cRes, sRes] = await Promise.all([
          fetch(`/api/chapters/${chapterId}`),
          fetch(`/api/scenes?chapterId=${chapterId}`),
        ]);
        const cData = await cRes.json();
        const sData = await sRes.json();
        if (cData.success) setChapter(cData.data);
        if (sData.success) {
          setScenes((sData.data || []).sort((a: any, b: any) => (a.order || 0) - (b.order || 0)));
        }
      } finally {
        setLoading(false);
      }
    })();
  }, [chapterId]);

  const withAudio = useMemo(() => scenes.filter((s) => s.audio?.objectKey), [scenes]);
  const withoutAudio = scenes.length - withAudio.length;
  const readyCount = Object.keys(previewUrls).length;
  const savedCount = Object.values(rowState).filter((s) => s === 'saved').length;

  /** Generate the cleaned preview for one scene — nothing is saved. */
  const previewScene = async (scene: any) => {
    const id = scene._id;
    if (rowState[id] === 'cleaning' || rowState[id] === 'saving') return;
    setRowState((p) => ({ ...p, [id]: 'cleaning' }));
    setRowErr((p) => ({ ...p, [id]: '' }));
    try {
      const res = await fetch(`/api/scenes/${id}/audio-preview`);
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.error || `Preview failed (${res.status})`);
      }
      const blob = await res.blob();
      if (previewUrls[id]) URL.revokeObjectURL(previewUrls[id]);
      setPreviewUrls((p) => ({ ...p, [id]: URL.createObjectURL(blob) }));
      setRowState((p) => ({ ...p, [id]: 'ready' }));
    } catch (e: any) {
      setRowState((p) => ({ ...p, [id]: 'error' }));
      setRowErr((p) => ({ ...p, [id]: e.message || 'failed' }));
    }
  };

  /** Clean ALL scenes sequentially — previews only, nothing saved yet. */
  const previewAll = async () => {
    for (const s of withAudio) {
      if (rowState[s._id] === 'saved' || previewUrls[s._id]) continue;
      await previewScene(s);
    }
  };

  /** Save the approved cleaned audio for one scene. */
  const saveScene = async (scene: any) => {
    const id = scene._id;
    setRowState((p) => ({ ...p, [id]: 'saving' }));
    try {
      const res = await fetch(`/api/scenes/${id}/audio-save`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Save failed');
      setScenes((prev) => prev.map((s) => (s._id === id ? { ...s, audio: data.data.audio, duration: data.data.duration, audioOriginal: scene.audioOriginal || scene.audio } : s)));
      if (previewUrls[id]) {
        URL.revokeObjectURL(previewUrls[id]);
        setPreviewUrls((p) => { const n = { ...p }; delete n[id]; return n; });
      }
      setRowState((p) => ({ ...p, [id]: 'saved' }));
      setMsg(`Saved cleaned audio — ${scene.title}`);
      setTimeout(() => setMsg(''), 4000);
    } catch (e: any) {
      setRowState((p) => ({ ...p, [id]: 'ready' }));
      setRowErr((p) => ({ ...p, [id]: e.message || 'save failed' }));
    }
  };

  /** Save every scene that has a generated preview. */
  const saveAllReady = async () => {
    for (const s of withAudio) {
      if (!previewUrls[s._id]) continue;
      await saveScene(s);
    }
  };

  /** Restore one scene back to its original backup. */
  const restoreScene = async (scene: any) => {
    const id = scene._id;
    try {
      const res = await fetch(`/api/scenes/${id}/audio-restore`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Restore failed');
      setScenes((prev) => prev.map((s) => (s._id === id ? { ...s, audio: data.data.audio, audioOriginal: null } : s)));
      setRowState((p) => ({ ...p, [id]: 'idle' }));
      setMsg(`Restored original — ${scene.title}`);
      setTimeout(() => setMsg(''), 4000);
    } catch (e: any) {
      setRowErr((p) => ({ ...p, [id]: e.message || 'restore failed' }));
    }
  };

  /** Restore ALL scenes back to originals. */
  const restoreAll = async () => {
    if (!confirm('Restore ORIGINAL audio on every scene? All cleaned versions will be deleted.')) return;
    setRestoring(true);
    try {
      const res = await fetch(`/api/chapters/${chapterId}/audio-restore`, { method: 'POST' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Restore failed');
      setScenes((prev) => prev.map((s) => (s.audioOriginal?.objectKey ? { ...s, audio: s.audioOriginal, audioOriginal: null } : s)));
      setRowState({});
      setPreviewUrls({});
      setMsg(`Restored original audio on ${data.data.restored} scene(s)`);
      setTimeout(() => setMsg(''), 6000);
    } catch (e: any) {
      setMsg(`Restore failed: ${e.message}`);
    } finally {
      setRestoring(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-neutral-950 flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-indigo-400" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-neutral-950 text-white">
      {/* Header */}
      <div className="bg-neutral-900 border-b border-neutral-800 px-4 py-3 flex flex-wrap items-center justify-between gap-3 sticky top-0 z-10">
        <div className="flex items-center space-x-3">
          <Link
            href={`/chapters/${chapterId}/studio`}
            className="text-neutral-400 hover:text-white flex items-center space-x-1.5 text-xs font-semibold"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Studio</span>
          </Link>
          <div>
            <h1 className="text-sm font-bold flex items-center space-x-2">
              <Music2 className="w-4 h-4 text-cyan-400" />
              <span>Audio Cleanup — {chapter?.title || 'Chapter'}</span>
            </h1>
            <p className="text-[11px] text-neutral-400">
              {withAudio.length} scenes with audio{withoutAudio > 0 ? ` · ${withoutAudio} silent` : ''} · {readyCount} previewed · {savedCount} saved
            </p>
          </div>
        </div>
        <div className="flex items-center space-x-2">
          <button
            type="button"
            onClick={previewAll}
            className="bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5"
            title="Generate cleaned previews for every scene (nothing is saved until you approve)"
          >
            <Wand2 className="w-3.5 h-3.5 text-cyan-400" />
            <span>Clean all (preview)</span>
          </button>
          <button
            type="button"
            onClick={saveAllReady}
            disabled={readyCount === 0}
            className="bg-cyan-700 hover:bg-cyan-600 disabled:opacity-50 text-white px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5"
            title="Save the cleaned version for every scene you've previewed"
          >
            <Save className="w-3.5 h-3.5" />
            <span>Save all previewed ({readyCount})</span>
          </button>
          <button
            type="button"
            onClick={restoreAll}
            disabled={restoring}
            className="bg-neutral-800 hover:bg-rose-950 border border-neutral-700 hover:border-rose-700 text-neutral-300 hover:text-rose-300 px-3.5 py-1.5 rounded-xl text-xs font-bold flex items-center space-x-1.5 disabled:opacity-50"
            title="Undo cleanup on every scene — originals are restored"
          >
            {restoring ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
            <span>Restore all originals</span>
          </button>
        </div>
      </div>

      {msg && (
        <div className="mx-4 mt-3 p-2.5 bg-emerald-950/60 border border-emerald-800/80 rounded-xl text-[11px] text-emerald-300 text-center">
          ✓ {msg}
        </div>
      )}

      {/* Scene list */}
      <div className="p-4 space-y-3 max-w-4xl mx-auto">
        {withAudio.length === 0 && (
          <p className="text-neutral-500 text-sm text-center py-12">No scenes have audio yet — generate or record voices first.</p>
        )}
        {withAudio.map((scene) => {
          const st = rowState[scene._id] || 'idle';
          const cleaned = st === 'saved' || !!scene.audioOriginal?.objectKey;
          return (
            <div
              key={scene._id}
              className={`bg-neutral-900 border rounded-2xl p-4 transition-colors ${
                cleaned ? 'border-emerald-800/60' : 'border-neutral-800'
              }`}
            >
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center space-x-2 min-w-0">
                  <span className="text-xs font-bold text-white truncate">{scene.title}</span>
                  {cleaned && (
                    <span className="text-[10px] font-bold text-emerald-400 bg-emerald-950/60 border border-emerald-800/60 rounded-full px-2 py-0.5 flex items-center space-x-1">
                      <Check className="w-3 h-3" />
                      <span>{st === 'saved' ? 'cleaned ✓' : 'has backup'}</span>
                    </span>
                  )}
                </div>
                <span className="text-[10px] text-neutral-500 shrink-0">
                  {scene.audio?.duration ? `${scene.audio.duration.toFixed(1)}s` : ''}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {/* Original */}
                <div>
                  <p className="text-[10px] font-bold uppercase text-neutral-500 mb-1">Original</p>
                  <audio controls src={scene.audio?.url} className="w-full h-9" />
                </div>
                {/* Cleaned preview */}
                <div>
                  <p className="text-[10px] font-bold uppercase text-cyan-400 mb-1">Cleaned + Enhanced</p>
                  {st === 'cleaning' ? (
                    <div className="flex items-center space-x-2 py-2 text-cyan-300 text-xs">
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Cleaning…</span>
                    </div>
                  ) : previewUrls[scene._id] ? (
                    <audio controls src={previewUrls[scene._id]} className="w-full h-9" />
                  ) : (
                    <p className="text-[11px] text-neutral-600 py-2">
                      {st === 'error' ? <span className="text-rose-400">{rowErr[scene._id]}</span> : 'Click "Clean" to generate a preview'}
                    </p>
                  )}
                </div>
              </div>

              <div className="flex items-center justify-end space-x-2 mt-3">
                {scene.audioOriginal?.objectKey && st !== 'saved' && (
                  <button
                    type="button"
                    onClick={() => restoreScene(scene)}
                    className="text-[11px] font-semibold text-rose-300 hover:text-rose-200 flex items-center space-x-1"
                    title="Restore the original audio, delete the cleaned one"
                  >
                    <RotateCcw className="w-3 h-3" />
                    <span>Restore original</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => previewScene(scene)}
                  disabled={st === 'cleaning' || st === 'saving'}
                  className="bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 border border-neutral-700 text-white text-xs font-bold px-3 py-1.5 rounded-xl flex items-center space-x-1.5"
                >
                  {st === 'cleaning' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Volume2 className="w-3.5 h-3.5 text-cyan-400" />}
                  <span>{previewUrls[scene._id] ? 'Re-clean' : 'Clean'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => saveScene(scene)}
                  disabled={st === 'saving'}
                  className="bg-cyan-700 hover:bg-cyan-600 disabled:opacity-50 text-white text-xs font-bold px-3.5 py-1.5 rounded-xl flex items-center space-x-1.5"
                  title={
                    previewUrls[scene._id]
                      ? 'Save the previewed cleaned audio to this scene'
                      : 'Clean + save without previewing'
                  }
                >
                  {st === 'saving' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                  <span>{previewUrls[scene._id] ? 'Save cleaned' : 'Clean + save'}</span>
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
