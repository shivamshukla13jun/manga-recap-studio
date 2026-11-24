/**
 * Kokoro TTS provider — local voice generation for scene narration.
 *
 * Talks to a Kokoro-FastAPI server (docker compose service "kokoro-tts",
 * image ghcr.io/remsky/kokoro-fastapi-cpu) which exposes an OpenAI-compatible
 * API: GET /v1/audio/voices and POST /v1/audio/speech. KOKORO_URL points at
 * the server (default http://localhost:8880).
 *
 * Speech is requested as WAV so the duration can be read straight from the
 * header — browsers decode it fine for preview and the exporter decodes it
 * into the mixed AAC track.
 */

import { unlimitedFetchInit } from '@/lib/ollama';

const kokoroUrl = () =>
  (process.env.KOKORO_URL || 'http://localhost:8880').replace(/\/+$/, '');

export async function kokoroReachable(): Promise<boolean> {
  try {
    const res = await fetch(`${kokoroUrl()}/health`, {
      signal: AbortSignal.timeout(3000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function listKokoroVoices(): Promise<string[]> {
  try {
    const res = await fetch(`${kokoroUrl()}/v1/audio/voices`, {
      signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) return [];
    const data = await res.json();
    const list = Array.isArray(data?.voices) ? data.voices : [];
    // Newer kokoro-fastapi returns voice objects ({id, name, ...}), older
    // builds return plain strings — handle both.
    return list
      .map((v: any) => (typeof v === 'string' ? v : String(v?.id || v?.name || '')))
      .filter(Boolean);
  } catch {
    return [];
  }
}

/** `af_heart` → "Heart — English (US), female". Falls back to the raw id. */
export function kokoroVoiceLabel(id: string): string {
  const m = id.match(/^([a-z])([fm])_([a-z]+)/i);
  if (!m) return id;
  const langs: Record<string, string> = {
    a: 'English (US)', b: 'English (UK)', e: 'Spanish', f: 'French',
    h: 'Hindi', i: 'Italian', j: 'Japanese', p: 'Portuguese', z: 'Chinese',
  };
  const name = m[3].charAt(0).toUpperCase() + m[3].slice(1);
  const lang = langs[m[1].toLowerCase()] || m[1];
  const gender = m[2].toLowerCase() === 'f' ? 'female' : 'male';
  return `${name} — ${lang}, ${gender}`;
}

export interface KokoroSpeechOptions {
  voice?: string;
  speed?: number;
  /** Kokoro language code: 'a' US English, 'h' Hindi, … (voice prefix). */
  langCode?: string;
}

/** Synthesize `text` and return the WAV audio bytes. */
export async function generateKokoroSpeech(
  text: string,
  opts: KokoroSpeechOptions = {}
): Promise<Buffer> {
  const res = await fetch(`${kokoroUrl()}/v1/audio/speech`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: 'kokoro',
      input: text,
      voice: opts.voice || 'af_heart',
      response_format: 'wav',
      speed: opts.speed ?? 1,
      stream: false,
      ...(opts.langCode ? { lang_code: opts.langCode } : {}),
    }),
    // CPU synthesis of long scenes can take a while — no fetch timeouts.
    ...(await unlimitedFetchInit()),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => '');
    throw new Error(`kokoro speech ${res.status}${detail ? `: ${detail.slice(0, 200)}` : ''}`);
  }
  return Buffer.from(await res.arrayBuffer());
}

/** Duration in seconds of a RIFF/WAV buffer, or 0 when it can't be parsed. */
/**
 * Kokoro streams WAV with placeholder RIFF/data sizes (0xFFFFFFFF), which
 * yields a bogus duration and makes browsers stall. Rewrite both sizes from
 * the real byte length.
 */
export function fixWavHeader(buf: Buffer): Buffer {
  if (buf.length < 44 || buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') return buf;
  const out = Buffer.from(buf);
  out.writeUInt32LE(out.length - 8, 4);
  let off = 12;
  while (off + 8 <= out.length) {
    const id = out.toString('ascii', off, off + 4);
    const size = out.readUInt32LE(off + 4);
    if (id === 'data') {
      out.writeUInt32LE(out.length - off - 8, off + 4);
      break;
    }
    off += 8 + size + (size % 2);
  }
  return out;
}

export function wavDurationSeconds(buf: Buffer): number {
  try {
    if (
      buf.length < 12 ||
      buf.toString('ascii', 0, 4) !== 'RIFF' ||
      buf.toString('ascii', 8, 12) !== 'WAVE'
    ) {
      return 0;
    }
    let off = 12;
    let byteRate = 0;
    while (off + 8 <= buf.length) {
      const id = buf.toString('ascii', off, off + 4);
      const size = buf.readUInt32LE(off + 4);
      if (id === 'fmt ' && off + 20 <= buf.length) byteRate = buf.readUInt32LE(off + 16);
      if (id === 'data') {
        return byteRate > 0 ? Math.round((size / byteRate) * 100) / 100 : 0;
      }
      off += 8 + size + (size % 2); // chunks are word-aligned
    }
  } catch {
    // fall through
  }
  return 0;
}
