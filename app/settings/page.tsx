'use client';

import React, { useEffect, useRef, useState } from 'react';
import Navbar from '@/components/Navbar';
import {
  Key,
  Plus,
  Trash2,
  Loader2,
  ChevronUp,
  ChevronDown,
  RotateCcw,
  AlertTriangle,
  X,
  Sparkles,
  ToggleLeft,
  ToggleRight,
  Bot,
  Download,
  CheckCircle2,
  Volume2,
  Play,
  Square,
  Music,
} from 'lucide-react';

export const dynamic = 'force-dynamic';

interface GeminiKeyRow {
  _id: string;
  label: string;
  hint: string;
  disabled: boolean;
  lastError: string;
  lastErrorAt: string | null;
  createdAt: string;
}

interface GeminiState {
  keys: GeminiKeyRow[];
  models: string[];
  customModels: boolean;
  defaultModels: string[];
}

interface PullInfo {
  status: string;
  done: number;
  total: number;
  error?: string;
}

interface OllamaState {
  reachable: boolean;
  pulled: string[];
  models: string[];
  defaultModel: string | null;
  customModels: boolean;
  defaultModels: string[];
  pulling: Record<string, PullInfo>;
}

const isPulled = (pulled: string[], model: string) =>
  pulled.some((p) => p === model || `${p}:latest` === model || p === `${model}:latest`);

const pullPct = (p?: PullInfo) =>
  p && p.total > 0 ? Math.min(100, Math.round((p.done / p.total) * 100)) : null;

export default function SettingsPage() {
  const [state, setState] = useState<GeminiState | null>(null);
  const [provider, setProvider] = useState<'gemini' | 'ollama'>('gemini');
  const [ollama, setOllama] = useState<OllamaState | null>(null);
  const [pulling, setPulling] = useState<Record<string, PullInfo>>({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [newKey, setNewKey] = useState('');
  const [newLabel, setNewLabel] = useState('');
  const [newModel, setNewModel] = useState('');
  const [newOllamaModel, setNewOllamaModel] = useState('');

  // TTS state
  type TtsProvider = 'kokoro' | 'gemini' | 'elevenlabs' | 'azure' | 'openai' | 'playht' | 'edge';
  interface TtsState { provider: TtsProvider; keys: Record<string, string>; voices: Record<string, string> }
  interface VoiceOption { id: string; label: string; lang?: string; gender?: string; source?: string }
  const [tts, setTts] = useState<TtsState | null>(null);
  const [ttsVoices, setTtsVoices] = useState<VoiceOption[]>([]);
  const [ttsKeyInputs, setTtsKeyInputs] = useState<Record<string, string>>({});
  const [ttsTesting, setTtsTesting] = useState(false);
  const [ttsTestAudio, setTtsTestAudio] = useState<string | null>(null);
  const [ttsTestError, setTtsTestError] = useState('');
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);

  // Background music (global — one track for every series/chapter)
  interface BgmState { url: string; fileName?: string; presetId?: string; volume: number }
  const [bgm, setBgm] = useState<BgmState | null>(null);
  const [bgmPresets, setBgmPresets] = useState<{ id: string; label: string; hint: string }[]>([]);
  const [bgmUploading, setBgmUploading] = useState(false);
  const [bgmTesting, setBgmTesting] = useState('');
  const [bgmTestAudio, setBgmTestAudio] = useState<string | null>(null);
  const [bgmTestLabel, setBgmTestLabel] = useState('');
  const bgmAudioRef = useRef<HTMLAudioElement | null>(null);
  const bgmInputRef = useRef<HTMLInputElement>(null);
  // AI music pick — analyzes a series' story and recommends a preset + volume
  const [seriesList, setSeriesList] = useState<{ _id: string; title: string }[]>([]);
  const [aiPickSeries, setAiPickSeries] = useState('');
  const [aiPicking, setAiPicking] = useState(false);
  const [aiPick, setAiPick] = useState<{ presetId: string; label: string; volume: number; reason: string } | null>(null);

  const loadSeries = async () => {
    try {
      const res = await fetch('/api/series');
      const data = await res.json();
      const list = (data.data || data.series || []) as any[];
      setSeriesList(list.map((s) => ({ _id: s._id, title: s.title })));
    } catch {}
  };

  const aiPickBgm = async () => {
    if (aiPicking) return;
    setAiPicking(true);
    setAiPick(null);
    try {
      const res = await fetch('/api/settings/bgm/ai-pick', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ seriesId: aiPickSeries || undefined }),
      });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'AI pick failed');
      setAiPick(data.data);
    } catch (e: any) {
      setError(`AI music pick failed: ${e.message || 'unknown'}`);
    } finally { setAiPicking(false); }
  };

  const loadBgm = async () => {
    try {
      const res = await fetch('/api/settings/bgm');
      const data = await res.json();
      if (data.success) {
        setBgm(data.data.bgm);
        setBgmPresets(data.data.presets || []);
      }
    } catch {}
  };

  const uploadBgm = async (file: File | undefined) => {
    if (!file) return;
    setBgmUploading(true);
    try {
      const fd = new FormData();
      fd.append('music', file);
      const res = await fetch('/api/settings/bgm', { method: 'POST', body: fd });
      const data = await res.json();
      if (data.success) setBgm(data.data.bgm);
      else setError(data.error || 'Music upload failed');
    } catch { setError('Music upload failed'); }
    finally {
      setBgmUploading(false);
      if (bgmInputRef.current) bgmInputRef.current.value = '';
    }
  };

  const selectBgmPreset = async (presetId: string) => {
    setBusy(true);
    try {
      const res = await fetch('/api/settings/bgm', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ presetId }),
      });
      const data = await res.json();
      if (data.success) setBgm(data.data.bgm);
      else setError(data.error || 'Failed to select preset');
    } catch { setError('Failed to select preset'); }
    finally { setBusy(false); }
  };

  const setBgmVolume = async (v: number) => {
    setBgm((prev) => (prev ? { ...prev, volume: v } : prev));
    await fetch('/api/settings/bgm', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ volume: v }),
    }).catch(() => {});
  };

  const removeBgm = async () => {
    if (!confirm('Remove background music? It applies to ALL series/chapters.')) return;
    await fetch('/api/settings/bgm', { method: 'DELETE' }).catch(() => {});
    setBgm(null);
  };

  /** Hear a real chapter's narration + a music track before committing. */
  const testBgm = async (presetId: string, label: string, volumeOverride?: number) => {
    if (bgmTesting) return;
    setBgmTesting(presetId || 'saved');
    setBgmTestLabel(label);
    if (bgmTestAudio) { URL.revokeObjectURL(bgmTestAudio); setBgmTestAudio(null); }
    try {
      const vol = volumeOverride ?? bgm?.volume ?? 0.15;
      const res = await fetch(`/api/settings/bgm/sample-mix?volume=${vol}${presetId ? `&presetId=${presetId}` : ''}`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: 'Test failed' }));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      setBgmTestAudio(URL.createObjectURL(blob));
      setTimeout(() => { bgmAudioRef.current?.play().catch(() => {}); }, 100);
    } catch (e: any) {
      setError(`Music test failed: ${e.message || 'unknown'}`);
    } finally { setBgmTesting(''); }
  };

  const TTS_PROVIDERS: { id: TtsProvider; label: string; desc: string; free: boolean }[] = [
    { id: 'kokoro', label: 'Kokoro (Local)', desc: 'Free, self-hosted Docker', free: true },
    { id: 'gemini', label: 'Gemini TTS', desc: 'Uses your existing Gemini key, 30+ voices', free: false },
    { id: 'elevenlabs', label: 'ElevenLabs', desc: '~$0.30/1K chars, premium voices', free: false },
    { id: 'azure', label: 'Azure Speech', desc: '~$0.015/1K chars, neural Hindi', free: false },
    { id: 'openai', label: 'OpenAI TTS', desc: '~$0.015/1K chars, 6 voices', free: false },
    { id: 'playht', label: 'PlayHT', desc: '~$0.05/1K chars, cloned voices', free: false },
    { id: 'edge', label: 'Edge TTS (Free)', desc: 'Free Microsoft voices, 300+, no key needed', free: true },
  ];

  const TTS_KEY_FIELDS: Record<string, { key: string; label: string; placeholder: string }[]> = {
    kokoro: [],
    gemini: [], // No key needed — reuses existing Gemini API keys from above
    elevenlabs: [{ key: 'elevenlabs', label: 'API Key', placeholder: 'xi-...' }],
    azure: [
      { key: 'azure', label: 'Speech Key', placeholder: 'Subscription key' },
      { key: 'azureRegion', label: 'Region', placeholder: 'eastus' },
    ],
    openai: [{ key: 'openai', label: 'API Key', placeholder: 'sk-...' }],
    playht: [
      { key: 'playhtApiKey', label: 'API Key', placeholder: 'pk_live_...' },
    ],
    edge: [], // No API key needed
  };

  const loadTts = async () => {
    try {
      const res = await fetch('/api/settings/tts');
      const data = await res.json();
      if (data.success) {
        setTts(data.data);
        setTtsKeyInputs({});
        loadTtsVoices(data.data.provider);
      }
    } catch {}
  };

  const loadTtsVoices = async (p?: string) => {
    try {
      const res = await fetch(`/api/tts/voices${p ? `?provider=${p}` : ''}`);
      const data = await res.json();
      if (data.success) setTtsVoices(data.data.voices || []);
    } catch {}
  };

  const saveTts = async (update: Partial<TtsState>) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/api/settings/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(update),
      });
      const data = await res.json();
      if (data.success) {
        setTts(data.data);
        setTtsKeyInputs({});
        if (update.provider) loadTtsVoices(update.provider);
      } else setError(data.error || 'Failed to save TTS settings');
    } catch { setError('Failed to save TTS settings'); }
    finally { setBusy(false); }
  };

  const testTts = async () => {
    if (ttsTesting || !tts) return;
    setTtsTesting(true);
    setTtsTestError('');
    if (ttsTestAudio) { URL.revokeObjectURL(ttsTestAudio); setTtsTestAudio(null); }
    try {
      // Send unsaved key inputs so user can test before saving
      const keys: Record<string, string> = {};
      for (const [k, v] of Object.entries(ttsKeyInputs)) {
        if (v && !v.includes('…')) keys[k] = v;
      }
      const res = await fetch('/api/tts/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          provider: tts.provider,
          voice: tts.voices[tts.provider],
          lang: 'hi',
          keys: Object.keys(keys).length ? keys : undefined,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: 'Test failed' }));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      setTtsTestAudio(url);
      // Auto-play
      setTimeout(() => { ttsAudioRef.current?.play().catch(() => {}); }, 100);
    } catch (e: any) {
      setTtsTestError(e.message || 'Test failed');
    } finally { setTtsTesting(false); }
  };

  const refreshOllama = async () => {
    try {
      const res = await fetch('/api/settings/ollama');
      const data = await res.json();
      if (data.success) {
        setOllama(data.data);
        setPulling(data.data.pulling || {});
      }
    } catch {}
  };

  const load = async () => {
    try {
      const [gRes, aiRes, oRes, ttsRes] = await Promise.all([
        fetch('/api/settings/gemini'),
        fetch('/api/settings/ai'),
        fetch('/api/settings/ollama'),
        fetch('/api/settings/tts'),
      ]);
      const gData = await gRes.json();
      if (gData.success) setState(gData.data);
      else setError(gData.error || 'Failed to load settings');
      const aiData = await aiRes.json();
      if (aiData.success) setProvider(aiData.data.provider);
      const oData = await oRes.json();
      if (oData.success) {
        setOllama(oData.data);
        setPulling(oData.data.pulling || {});
      }
      const ttsData = await ttsRes.json();
      if (ttsData.success) {
        setTts(ttsData.data);
        loadTtsVoices(ttsData.data.provider);
      }
      loadBgm();
      loadSeries();
    } catch {
      setError('Failed to load settings');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const t = setTimeout(load, 0);
    return () => clearTimeout(t);
  }, []);

  // Poll Ollama status while any pull is in-flight (covers server-side pulls too)
  const anyPullActive = Object.values(pulling).some(
    (p) => p.status !== 'success' && p.status !== 'error'
  );
  useEffect(() => {
    if (!anyPullActive) return;
    const iv = setInterval(refreshOllama, 2000);
    return () => clearInterval(iv);
  }, [anyPullActive]);

  const act = async (body: Record<string, any>) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/api/settings/gemini', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.success) setState(data.data);
      else setError(data.error || 'Action failed');
    } catch {
      setError('Action failed');
    } finally {
      setBusy(false);
    }
  };

  const ollamaAct = async (body: Record<string, any>) => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/api/settings/ollama', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.success) setOllama(data.data);
      else setError(data.error || 'Action failed');
    } catch {
      setError('Action failed');
    } finally {
      setBusy(false);
    }
  };

  const switchProvider = async (p: 'gemini' | 'ollama') => {
    setProvider(p);
    try {
      await fetch('/api/settings/ai', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: p }),
      });
    } catch {
      setError('Failed to switch provider');
    }
  };

  const downloadModel = async (model: string) => {
    setPulling((p) => ({ ...p, [model]: { status: 'starting', done: 0, total: 0 } }));
    try {
      const res = await fetch('/api/settings/ollama/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model }),
      });
      if (!res.ok || !res.body) throw new Error('pull request failed');
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop() || '';
        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const p = JSON.parse(line);
            setPulling((prev) => ({
              ...prev,
              [model]: {
                status: p.status || '',
                done: p.completed || 0,
                total: p.total || 0,
                error: p.error,
              },
            }));
          } catch {}
        }
      }
      await refreshOllama();
    } catch (e: any) {
      setPulling((p) => ({
        ...p,
        [model]: { status: 'error', done: 0, total: 0, error: e?.message || 'pull failed' },
      }));
    }
  };

  const addKey = async () => {
    if (!newKey.trim()) return;
    await act({ action: 'add-key', key: newKey.trim(), label: newLabel.trim() });
    setNewKey('');
    setNewLabel('');
  };

  const addModel = async () => {
    if (!newModel.trim()) return;
    await act({ action: 'add-model', model: newModel.trim() });
    setNewModel('');
  };

  const addOllamaModel = async () => {
    if (!newOllamaModel.trim()) return;
    await ollamaAct({ action: 'add-model', model: newOllamaModel.trim() });
    setNewOllamaModel('');
  };

  const fmtError = (k: GeminiKeyRow) => {
    if (k.lastError === 'quota') return 'quota exceeded';
    if (k.lastError === 'invalid') return 'invalid key — auto-disabled';
    return '';
  };

  return (
    <div className="min-h-screen bg-neutral-950 text-white">
      <Navbar />
      <main className="max-w-3xl mx-auto px-4 py-8">
        <h1 className="text-2xl font-bold mb-1">Settings</h1>
        <p className="text-sm text-neutral-500 mb-8">
          AI powers Hindi translation and AI SEO — pick a provider, add Gemini keys, or manage local
          Ollama models.
        </p>

        {error && (
          <div className="mb-4 p-3 bg-red-950/60 border border-red-800/80 rounded-xl text-sm text-red-300 flex items-center space-x-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading ? (
          <div className="flex items-center space-x-2 text-neutral-500 text-sm">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>Loading…</span>
          </div>
        ) : state ? (
          <div className="space-y-8">
            {/* ---- AI Provider ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <h2 className="text-sm font-semibold uppercase tracking-wide mb-1">AI Provider</h2>
              <p className="text-xs text-neutral-500 mb-4">
                Used for Hindi translation and AI SEO. If the active provider fails, the other is
                tried automatically.
              </p>
              <div className="grid grid-cols-2 gap-2">
                {(
                  [
                    { id: 'gemini', label: 'Gemini', desc: 'Google API keys, automatic failover' },
                    { id: 'ollama', label: 'Ollama', desc: 'Local models, runs on your machine' },
                  ] as const
                ).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => switchProvider(p.id)}
                    className={`text-left border rounded-xl px-4 py-3 transition-colors ${
                      provider === p.id
                        ? 'border-indigo-500 bg-indigo-600/10'
                        : 'border-neutral-800 bg-neutral-950 hover:border-neutral-700'
                    }`}
                  >
                    <div className="flex items-center space-x-2">
                      <div
                        className={`w-2 h-2 rounded-full ${
                          provider === p.id ? 'bg-indigo-400' : 'bg-neutral-700'
                        }`}
                      />
                      <span className="text-sm font-semibold">{p.label}</span>
                      {provider === p.id && (
                        <span className="text-[10px] text-indigo-300 font-medium">active</span>
                      )}
                    </div>
                    <p className="text-[11px] text-neutral-500 mt-1">{p.desc}</p>
                  </button>
                ))}
              </div>
            </section>

            {/* ---- Ollama ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <div className="flex items-center justify-between mb-1">
                <div className="flex items-center space-x-2">
                  <Bot className="w-4 h-4 text-emerald-400" />
                  <h2 className="text-sm font-semibold uppercase tracking-wide">Ollama Models</h2>
                </div>
                <div className="flex items-center space-x-2">
                  <span
                    className={`flex items-center space-x-1.5 text-[10px] px-2 py-0.5 rounded-full border ${
                      ollama?.reachable
                        ? 'border-emerald-500/50 text-emerald-300'
                        : 'border-red-500/50 text-red-300'
                    }`}
                  >
                    <span
                      className={`w-1.5 h-1.5 rounded-full ${
                        ollama?.reachable ? 'bg-emerald-400' : 'bg-red-400'
                      }`}
                    />
                    <span>{ollama?.reachable ? 'connected' : 'offline'}</span>
                  </span>
                  {ollama?.customModels && (
                    <button
                      type="button"
                      onClick={() => ollamaAct({ action: 'reset-models' })}
                      disabled={busy}
                      className="flex items-center space-x-1 text-[11px] text-neutral-400 hover:text-white transition-colors"
                      title="Restore the default model chain"
                    >
                      <RotateCcw className="w-3 h-3" />
                      <span>Reset</span>
                    </button>
                  )}
                </div>
              </div>
              <p className="text-xs text-neutral-500 mb-4">
                Tried in order — the first model is the default. Models are downloaded automatically
                only when needed, or pull them manually below.
              </p>

              {ollama && !ollama.reachable && (
                <div className="mb-4 p-2.5 bg-amber-950/50 border border-amber-800/60 rounded-lg text-[11px] text-amber-300">
                  Ollama isn&apos;t reachable — start it with <code className="bg-neutral-800 px-1 rounded">ollama serve</code> or the desktop app.
                </div>
              )}

              {ollama && (
                <>
                  <ul className="space-y-1.5 mb-4">
                    {ollama.models.map((m, i) => {
                      const pulled = isPulled(ollama.pulled, m);
                      const pull = pulling[m];
                      const active = pull && pull.status !== 'success' && pull.status !== 'error';
                      const pct = pullPct(pull);
                      return (
                        <li
                          key={m}
                          className="bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2"
                        >
                          <div className="flex items-center justify-between">
                            <div className="flex items-center space-x-3 min-w-0">
                              <span className="text-[10px] text-neutral-600 font-mono w-4">{i + 1}</span>
                              <span className="text-sm font-mono truncate">{m}</span>
                              {i === 0 && (
                                <span className="text-[9px] px-1.5 py-0.5 rounded border border-indigo-500/50 text-indigo-300 uppercase tracking-wide shrink-0">
                                  default
                                </span>
                              )}
                              {pulled ? (
                                <span className="flex items-center space-x-1 text-[10px] text-emerald-400 shrink-0">
                                  <CheckCircle2 className="w-3 h-3" />
                                  <span>downloaded</span>
                                </span>
                              ) : active ? null : (
                                <span className="text-[10px] text-neutral-500 shrink-0">not downloaded</span>
                              )}
                            </div>
                            <div className="flex items-center space-x-1 shrink-0">
                              {!pulled && !active && ollama.reachable && (
                                <button
                                  type="button"
                                  onClick={() => downloadModel(m)}
                                  disabled={busy}
                                  className="flex items-center space-x-1 text-[11px] px-2 py-1 rounded bg-indigo-600/20 hover:bg-indigo-600/30 border border-indigo-500/50 text-indigo-300 transition-colors"
                                >
                                  <Download className="w-3 h-3" />
                                  <span>Download</span>
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => ollamaAct({ action: 'move-model', model: m, dir: -1 })}
                                disabled={busy || i === 0 || !!active}
                                className="p-1 text-neutral-500 hover:text-white disabled:opacity-30 transition-colors"
                              >
                                <ChevronUp className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                onClick={() => ollamaAct({ action: 'move-model', model: m, dir: 1 })}
                                disabled={busy || i === ollama.models.length - 1 || !!active}
                                className="p-1 text-neutral-500 hover:text-white disabled:opacity-30 transition-colors"
                              >
                                <ChevronDown className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                onClick={() => ollamaAct({ action: 'remove-model', model: m })}
                                disabled={busy || ollama.models.length <= 1 || !!active}
                                className="p-1 text-neutral-500 hover:text-red-400 disabled:opacity-30 transition-colors"
                              >
                                <X className="w-4 h-4" />
                              </button>
                            </div>
                          </div>
                          {pull && (
                            <div className="mt-2">
                              <div className="flex items-center justify-between text-[10px] mb-1">
                                <span className={pull.status === 'error' ? 'text-red-400' : 'text-neutral-400'}>
                                  {pull.status === 'error'
                                    ? `failed: ${pull.error || pull.status}`
                                    : pull.status === 'success'
                                      ? 'download complete'
                                      : pull.status || 'downloading…'}
                                </span>
                                {pct !== null && pull.status !== 'error' && (
                                  <span className="text-neutral-500 font-mono">
                                    {pct}% · {(pull.done / 1e9).toFixed(1)}/{(pull.total / 1e9).toFixed(1)} GB
                                  </span>
                                )}
                              </div>
                              <div className="h-1.5 bg-neutral-800 rounded-full overflow-hidden">
                                <div
                                  className={`h-full rounded-full transition-all ${
                                    pull.status === 'error'
                                      ? 'bg-red-500'
                                      : pull.status === 'success'
                                        ? 'bg-emerald-500'
                                        : 'bg-indigo-500'
                                  }`}
                                  style={{ width: `${pull.status === 'success' ? 100 : (pct ?? 8)}%` }}
                                />
                              </div>
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ul>

                  <div className="flex space-x-2">
                    <input
                      type="text"
                      value={newOllamaModel}
                      onChange={(e) => setNewOllamaModel(e.target.value)}
                      placeholder="e.g. qwen3:8b"
                      className="flex-1 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-indigo-500"
                    />
                    <button
                      type="button"
                      onClick={addOllamaModel}
                      disabled={busy || !newOllamaModel.trim()}
                      className="flex items-center space-x-1.5 bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 disabled:opacity-50 px-3.5 py-2 rounded-lg text-sm font-semibold transition-colors"
                    >
                      <Plus className="w-4 h-4" />
                      <span>Add model</span>
                    </button>
                  </div>
                </>
              )}
            </section>

            {/* ---- API Keys ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <div className="flex items-center space-x-2 mb-1">
                <Key className="w-4 h-4 text-amber-400" />
                <h2 className="text-sm font-semibold uppercase tracking-wide">Gemini API Keys</h2>
              </div>
              <p className="text-xs text-neutral-500 mb-4">
                Add multiple keys — if one exceeds its quota or is rejected, the next is tried. Keys
                are stored in the database and never shown in full.
              </p>

              <div className="flex space-x-2 mb-4">
                <input
                  type="text"
                  value={newKey}
                  onChange={(e) => setNewKey(e.target.value)}
                  placeholder="Paste a Gemini API key"
                  className="flex-1 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-indigo-500"
                />
                <input
                  type="text"
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                  placeholder="Label (optional)"
                  className="w-36 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
                />
                <button
                  type="button"
                  onClick={addKey}
                  disabled={busy || !newKey.trim()}
                  className="flex items-center space-x-1.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 px-3.5 py-2 rounded-lg text-sm font-semibold transition-colors"
                >
                  {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
                  <span>Add</span>
                </button>
              </div>

              {state.keys.length === 0 ? (
                <p className="text-xs text-neutral-500 italic">
                  No keys yet — Hindi translation and AI SEO will use Ollama or free fallbacks until you add one.
                </p>
              ) : (
                <ul className="space-y-2">
                  {state.keys.map((k, i) => (
                    <li
                      key={k._id}
                      className={`flex items-center justify-between bg-neutral-950 border rounded-lg px-3 py-2.5 ${
                        k.disabled ? 'border-neutral-800 opacity-50' : 'border-neutral-800'
                      }`}
                    >
                      <div className="flex items-center space-x-3 min-w-0">
                        <span className="text-[10px] text-neutral-600 font-mono w-4">#{i + 1}</span>
                        <div className="min-w-0">
                          <div className="text-sm font-mono truncate">
                            {k.label ? <span className="font-sans font-medium mr-2">{k.label}</span> : null}
                            <span className="text-neutral-400">{k.hint}</span>
                          </div>
                          {fmtError(k) && (
                            <div className={`text-[11px] mt-0.5 ${k.lastError === 'invalid' ? 'text-red-400' : 'text-amber-400'}`}>
                              {fmtError(k)}
                              {k.lastErrorAt ? ` · ${new Date(k.lastErrorAt).toLocaleString()}` : ''}
                            </div>
                          )}
                          {k.disabled && !k.lastError && <div className="text-[11px] text-neutral-500 mt-0.5">disabled</div>}
                        </div>
                      </div>
                      <div className="flex items-center space-x-1.5 shrink-0">
                        <button
                          type="button"
                          onClick={() => act({ action: 'toggle-key', id: k._id, disabled: !k.disabled })}
                          disabled={busy}
                          title={k.disabled ? 'Enable key' : 'Disable key'}
                          className="p-1.5 text-neutral-400 hover:text-white transition-colors"
                        >
                          {k.disabled ? <ToggleLeft className="w-4.5 h-4.5" /> : <ToggleRight className="w-4.5 h-4.5 text-emerald-400" />}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (confirm(`Delete key ${k.hint}?`)) act({ action: 'remove-key', id: k._id });
                          }}
                          disabled={busy}
                          className="p-1.5 text-neutral-500 hover:text-red-400 transition-colors"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* ---- Gemini Model chain ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <div className="flex items-center justify-between mb-1">
                <div className="flex items-center space-x-2">
                  <Sparkles className="w-4 h-4 text-purple-400" />
                  <h2 className="text-sm font-semibold uppercase tracking-wide">Gemini Model Chain</h2>
                </div>
                <div className="flex items-center space-x-2">
                  <span className={`text-[10px] px-2 py-0.5 rounded-full border ${state.customModels ? 'border-indigo-500/50 text-indigo-300' : 'border-neutral-700 text-neutral-500'}`}>
                    {state.customModels ? 'custom' : 'defaults'}
                  </span>
                  {state.customModels && (
                    <button
                      type="button"
                      onClick={() => act({ action: 'reset-models' })}
                      disabled={busy}
                      className="flex items-center space-x-1 text-[11px] text-neutral-400 hover:text-white transition-colors"
                      title="Restore the default model chain"
                    >
                      <RotateCcw className="w-3 h-3" />
                      <span>Reset</span>
                    </button>
                  )}
                </div>
              </div>
              <p className="text-xs text-neutral-500 mb-4">
                Tried in order for each API key — move overloaded or slow models down, add new ones at the end.
              </p>

              <ul className="space-y-1.5 mb-4">
                {state.models.map((m, i) => (
                  <li key={m} className="flex items-center justify-between bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2">
                    <div className="flex items-center space-x-3">
                      <span className="text-[10px] text-neutral-600 font-mono w-4">{i + 1}</span>
                      <span className="text-sm font-mono">{m}</span>
                      {i === 0 && (
                        <span className="text-[9px] px-1.5 py-0.5 rounded border border-indigo-500/50 text-indigo-300 uppercase tracking-wide">
                          default
                        </span>
                      )}
                    </div>
                    <div className="flex items-center space-x-1">
                      <button
                        type="button"
                        onClick={() => act({ action: 'move-model', model: m, dir: -1 })}
                        disabled={busy || i === 0}
                        className="p-1 text-neutral-500 hover:text-white disabled:opacity-30 transition-colors"
                      >
                        <ChevronUp className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => act({ action: 'move-model', model: m, dir: 1 })}
                        disabled={busy || i === state.models.length - 1}
                        className="p-1 text-neutral-500 hover:text-white disabled:opacity-30 transition-colors"
                      >
                        <ChevronDown className="w-4 h-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => act({ action: 'remove-model', model: m })}
                        disabled={busy || state.models.length <= 1}
                        className="p-1 text-neutral-500 hover:text-red-400 disabled:opacity-30 transition-colors"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>

              <div className="flex space-x-2">
                <input
                  type="text"
                  value={newModel}
                  onChange={(e) => setNewModel(e.target.value)}
                  placeholder="e.g. gemini-3.9-flash"
                  className="flex-1 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-indigo-500"
                />
                <button
                  type="button"
                  onClick={addModel}
                  disabled={busy || !newModel.trim()}
                  className="flex items-center space-x-1.5 bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 disabled:opacity-50 px-3.5 py-2 rounded-lg text-sm font-semibold transition-colors"
                >
                  <Plus className="w-4 h-4" />
                  <span>Add model</span>
                </button>
              </div>
            </section>

            {/* ---- TTS Voice Provider ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <div className="flex items-center space-x-2 mb-1">
                <Volume2 className="w-4 h-4 text-cyan-400" />
                <h2 className="text-sm font-semibold uppercase tracking-wide">Voice (TTS) Provider</h2>
              </div>
              <p className="text-xs text-neutral-500 mb-4">
                Pick a text-to-speech service for scene narration. Kokoro is free &amp; local; paid providers
                offer higher-quality Hindi voices. Add an API key, pick a voice, and click Test to hear it.
              </p>

              {/* Provider cards */}
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mb-5">
                {TTS_PROVIDERS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => saveTts({ provider: p.id })}
                    className={`text-left border rounded-xl px-3 py-2.5 transition-colors ${
                      tts?.provider === p.id
                        ? 'border-cyan-500 bg-cyan-600/10'
                        : 'border-neutral-800 bg-neutral-950 hover:border-neutral-700'
                    }`}
                  >
                    <div className="flex items-center space-x-2">
                      <div className={`w-2 h-2 rounded-full ${tts?.provider === p.id ? 'bg-cyan-400' : 'bg-neutral-700'}`} />
                      <span className="text-xs font-semibold">{p.label}</span>
                      {p.free && <span className="text-[9px] text-emerald-400 font-medium">FREE</span>}
                    </div>
                    <p className="text-[10px] text-neutral-500 mt-0.5">{p.desc}</p>
                  </button>
                ))}
              </div>

              {/* API key fields for the active provider */}
              {tts && TTS_KEY_FIELDS[tts.provider]?.length > 0 && (
                <div className="space-y-2 mb-4">
                  <p className="text-xs font-semibold text-neutral-300">API Keys for {TTS_PROVIDERS.find((p) => p.id === tts.provider)?.label}</p>
                  {TTS_KEY_FIELDS[tts.provider].map((f) => (
                    <div key={f.key} className="flex space-x-2">
                      <label className="text-xs text-neutral-400 w-20 pt-2 shrink-0">{f.label}</label>
                      <input
                        type="text"
                        value={ttsKeyInputs[f.key] ?? tts.keys[f.key] ?? ''}
                        onChange={(e) => setTtsKeyInputs((prev) => ({ ...prev, [f.key]: e.target.value }))}
                        placeholder={f.placeholder}
                        className="flex-1 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                  ))}
                  <button
                    type="button"
                    onClick={() => {
                      const clean: Record<string, string> = {};
                      for (const [k, v] of Object.entries(ttsKeyInputs)) {
                        if (v && !v.includes('\u2026')) clean[k] = v;
                      }
                      if (Object.keys(clean).length) saveTts({ keys: clean });
                    }}
                    disabled={busy || !Object.values(ttsKeyInputs).some((v) => v && !v.includes('\u2026'))}
                    className="flex items-center space-x-1.5 bg-cyan-600 hover:bg-cyan-700 disabled:opacity-50 px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors"
                  >
                    <Key className="w-3 h-3" />
                    <span>Save Keys</span>
                  </button>
                </div>
              )}

              {/* Gemini TTS note — no separate key needed */}
              {tts?.provider === 'gemini' && (
                <div className="mb-4 p-2.5 bg-emerald-950/50 border border-emerald-800/60 rounded-lg text-[11px] text-emerald-300">
                  Uses your existing Gemini API keys from above — no extra key needed. Model: <code className="bg-neutral-800 px-1 rounded">gemini-2.5-flash-preview-tts</code>
                </div>
              )}

              {/* Voice picker */}
              {tts && ttsVoices.length > 0 && (
                <div className="mb-4">
                  <label className="text-xs font-semibold text-neutral-300 block mb-1.5">Voice</label>
                  <select
                    value={tts.voices[tts.provider] || ''}
                    onChange={(e) => saveTts({ voices: { [tts.provider]: e.target.value } })}
                    className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-cyan-500"
                  >
                    {ttsVoices.map((v) => (
                      <option key={v.id} value={v.source ? `${v.source}:${v.id}` : v.id}>
                        {v.label}{v.gender ? ` (${v.gender})` : ''}{v.lang ? ` [${v.lang}]` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Test button + audio player */}
              <div className="flex items-center space-x-3">
                <button
                  type="button"
                  onClick={testTts}
                  disabled={ttsTesting}
                  className="flex items-center space-x-1.5 bg-cyan-600/20 hover:bg-cyan-600/30 border border-cyan-500/50 text-cyan-300 px-4 py-2 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50"
                >
                  {ttsTesting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                  <span>{ttsTesting ? 'Generating\u2026' : 'Test Voice (Hindi sample)'}</span>
                </button>
                {ttsTestAudio && (
                  <audio ref={ttsAudioRef} src={ttsTestAudio} controls className="h-8 flex-1" />
                )}
              </div>
              {ttsTestError && (
                <p className="text-xs text-red-400 mt-2">{ttsTestError}</p>
              )}
            </section>

            {/* ---- Background Music (global) ---- */}
            <section className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5">
              <div className="flex items-center space-x-2 mb-1">
                <Music className="w-4 h-4 text-emerald-400" />
                <h2 className="text-sm font-semibold uppercase tracking-wide">Background Music</h2>
              </div>
              <p className="text-xs text-neutral-500 mb-4">
                ONE track for every series &amp; chapter — loops under the narration in previews, exports and
                renders. It also helps mask leftover hiss/breath noise under the voice. Use a preset below or
                upload your own mp3/wav.
              </p>

              {/* AI pick — reads a series' story and recommends the best track */}
              <div className="flex items-center space-x-2 mb-3">
                <select
                  value={aiPickSeries}
                  onChange={(e) => setAiPickSeries(e.target.value)}
                  className="flex-1 bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                >
                  <option value="">All series (whole library mood)</option>
                  {seriesList.map((s) => (
                    <option key={s._id} value={s._id}>{s.title}</option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={aiPickBgm}
                  disabled={aiPicking}
                  className="flex items-center space-x-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold disabled:opacity-50 shrink-0"
                  title="AI reads the story and picks the best-fitting music + volume"
                >
                  {aiPicking ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                  <span>{aiPicking ? 'Thinking…' : 'AI Suggest'}</span>
                </button>
              </div>
              {aiPick && (
                <div className="mb-4 p-3 bg-emerald-950/40 border border-emerald-800/60 rounded-xl">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-bold text-emerald-300">AI picked: {aiPick.label} @ {Math.round(aiPick.volume * 100)}%</p>
                      {aiPick.reason && <p className="text-[11px] text-neutral-400 mt-0.5">{aiPick.reason}</p>}
                    </div>
                    <div className="flex items-center space-x-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => testBgm(aiPick.presetId, `${aiPick.label} (AI pick)`, aiPick.volume)}
                        disabled={!!bgmTesting}
                        className="flex items-center space-x-1 px-2.5 py-1.5 rounded-lg bg-cyan-600/20 border border-cyan-500/40 text-cyan-300 text-[10px] font-semibold disabled:opacity-50"
                      >
                        {bgmTesting === aiPick.presetId ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />}
                        <span>Test</span>
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await selectBgmPreset(aiPick.presetId);
                          await setBgmVolume(aiPick.volume);
                        }}
                        disabled={busy}
                        className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold disabled:opacity-50"
                      >
                        Use it
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {/* Preset tracks */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mb-4">
                {bgmPresets.map((p) => (
                  <div
                    key={p.id}
                    className={`border rounded-xl px-3 py-2.5 transition-colors ${
                      bgm?.presetId === p.id
                        ? 'border-emerald-500 bg-emerald-600/10'
                        : 'border-neutral-800 bg-neutral-950 hover:border-neutral-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center space-x-2 min-w-0">
                        <div className={`w-2 h-2 rounded-full shrink-0 ${bgm?.presetId === p.id ? 'bg-emerald-400' : 'bg-neutral-700'}`} />
                        <span className="text-xs font-semibold truncate">{p.label}</span>
                      </div>
                      <div className="flex items-center space-x-1.5 shrink-0">
                        <button
                          type="button"
                          onClick={() => testBgm(p.id, p.label)}
                          disabled={!!bgmTesting}
                          className="flex items-center space-x-1 px-2 py-1 rounded-lg bg-cyan-600/20 border border-cyan-500/40 text-cyan-300 text-[10px] font-semibold disabled:opacity-50"
                          title="Hear it mixed with a real chapter narration"
                        >
                          {bgmTesting === p.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />}
                          <span>Test</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectBgmPreset(p.id)}
                          disabled={busy}
                          className="px-2 py-1 rounded-lg bg-emerald-600/20 border border-emerald-500/40 text-emerald-300 text-[10px] font-semibold disabled:opacity-50"
                        >
                          {bgm?.presetId === p.id ? 'Active' : 'Use'}
                        </button>
                      </div>
                    </div>
                    <p className="text-[10px] text-neutral-500 mt-1">{p.hint}</p>
                  </div>
                ))}
              </div>

              {/* Custom upload */}
              <div className="flex items-center space-x-2 mb-4">
                <input ref={bgmInputRef} type="file" accept="audio/*" className="hidden" onChange={(e) => uploadBgm(e.target.files?.[0])} />
                <button
                  type="button"
                  onClick={() => bgmInputRef.current?.click()}
                  disabled={bgmUploading}
                  className="flex items-center space-x-1.5 px-3.5 py-2 rounded-lg bg-neutral-800 border border-neutral-700 text-neutral-200 hover:border-neutral-500 text-xs font-semibold disabled:opacity-50"
                >
                  {bgmUploading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5 rotate-180" />}
                  <span>{bgm?.fileName ? `Replace (${bgm.fileName.slice(0, 24)})` : 'Upload your own track'}</span>
                </button>
                {bgm && !bgm.presetId && (
                  <button
                    type="button"
                    onClick={() => testBgm('', 'your track')}
                    disabled={!!bgmTesting}
                    className="flex items-center space-x-1 px-3 py-2 rounded-lg bg-cyan-600/20 border border-cyan-500/40 text-cyan-300 text-xs font-semibold disabled:opacity-50"
                  >
                    {bgmTesting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                    <span>Test</span>
                  </button>
                )}
                {bgm && (
                  <button
                    type="button"
                    onClick={removeBgm}
                    className="px-2.5 py-2 rounded-lg bg-neutral-800 border border-neutral-700 text-neutral-400 hover:text-rose-300 hover:border-rose-700"
                    title="Remove music"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {/* Volume */}
              {bgm && (
                <div className="flex items-center space-x-3 mb-3">
                  <label className="text-xs font-semibold text-neutral-300 shrink-0">Music volume</label>
                  <input
                    type="range" min={0} max={0.5} step={0.01}
                    value={bgm.volume ?? 0.15}
                    onChange={(e) => setBgmVolume(parseFloat(e.target.value))}
                    className="flex-1 accent-emerald-500"
                  />
                  <span className="text-xs text-neutral-400 w-10 text-right">{Math.round((bgm.volume ?? 0.15) * 100)}%</span>
                </div>
              )}

              {/* Sample-mix player */}
              {bgmTestAudio && (
                <div className="mt-2">
                  <p className="text-[11px] text-neutral-400 mb-1">
                    Sample: real chapter narration + <span className="text-emerald-300">{bgmTestLabel}</span>
                  </p>
                  <audio ref={bgmAudioRef} src={bgmTestAudio} controls className="h-9 w-full" />
                </div>
              )}
            </section>
          </div>
        ) : null}
      </main>
    </div>
  );
}
