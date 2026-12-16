/**
 * Unified TTS provider — speaks scene narration through any configured voice
 * service. The active provider + API keys + voice preferences are stored in
 * the Setting doc `tts`.
 *
 * Supported providers:
 *  - kokoro   (local, free — existing Kokoro-FastAPI container)
 *  - gemini   (Gemini TTS — reuses your existing Gemini API keys, no extra key)
 *  - elevenlabs
 *  - azure    (Azure Cognitive Services Speech)
 *  - openai   (OpenAI TTS)
 *  - playht   (PlayHT v2)
 *  - edge     (Microsoft Edge TTS — free, no key; shells out to `python -m edge_tts`)
 */
import { spawn } from 'child_process';
import { writeFile, readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';
import { connectDB } from '@/lib/mongodb';
import { Setting } from '@/models/Setting';
import {
  kokoroReachable,
  generateKokoroSpeech,
  fixWavHeader,
  wavDurationSeconds,
  listKokoroVoices,
  kokoroVoiceLabel,
  type KokoroSpeechOptions,
} from '@/lib/kokoro';

/* ------------------------------------------------------------------ */
/* Types                                                               */
/* ------------------------------------------------------------------ */

export type TtsProvider = 'kokoro' | 'gemini' | 'elevenlabs' | 'azure' | 'openai' | 'playht' | 'edge';

export interface TtsKeys {
  elevenlabs?: string;
  azure?: string;
  azureRegion?: string;
  openai?: string;
  playhtApiKey?: string;
}

export interface TtsVoices {
  kokoro?: string;
  gemini?: string;
  elevenlabs?: string;
  azure?: string;
  openai?: string;
  playht?: string;
  edge?: string;
}

export interface TtsConfig {
  provider: TtsProvider;
  keys: TtsKeys;
  voices: TtsVoices;
}

export interface VoiceInfo {
  id: string;
  label: string;
  lang?: string;
  gender?: string;
  /** PlayHT voice_source — needed alongside voice_id in the TTS request */
  source?: string;
}

export interface SynthResult {
  audio: Buffer;
  format: 'wav' | 'mp3';
  duration: number; // seconds
}

/* ------------------------------------------------------------------ */
/* Defaults                                                            */
/* ------------------------------------------------------------------ */

export const TTS_PROVIDERS: { id: TtsProvider; label: string; desc: string; free: boolean }[] = [
  { id: 'kokoro', label: 'Kokoro (Local)', desc: 'Free, self-hosted Docker container', free: true },
  { id: 'gemini', label: 'Gemini TTS', desc: 'Uses your existing Gemini key, 30+ voices', free: false },
  { id: 'elevenlabs', label: 'ElevenLabs', desc: 'Premium voices, ~$0.30/1K chars', free: false },
  { id: 'azure', label: 'Azure Speech', desc: 'Neural Hindi, ~$0.015/1K chars', free: false },
  { id: 'openai', label: 'OpenAI TTS', desc: '6 voices, ~$0.015/1K chars', free: false },
  { id: 'playht', label: 'PlayHT', desc: 'Cloned voices, ~$0.05/1K chars', free: false },
  { id: 'edge', label: 'Edge TTS (Free)', desc: 'Free Microsoft voices via Python edge-tts, no key needed', free: true },
];

const DEFAULT_VOICES: TtsVoices = {
  kokoro: 'hf_alpha',
  gemini: 'Kore',
  elevenlabs: 'pMsXgVXv3BLzUgSXRplE',
  azure: 'hi-IN-SwaraNeural',
  openai: 'alloy',
  playht: '',
  edge: 'hi-IN-SwaraNeural',
};

/** Max characters per single TTS request per provider. */
export const TTS_MAX_CHARS: Record<TtsProvider, number> = {
  kokoro: 10000,
  gemini: 8000,
  elevenlabs: 5000,
  azure: 10000,
  openai: 4096,
  playht: 5000,
  edge: 10000, // streams long text fine; keep chunks modest to bound subprocess time
};

/**
 * Split text into chunks that fit within maxChars.
 * Splits at paragraph boundaries (\n\n), then sentence ends, then hard cutoff.
 * Returns array of texts each ≤ maxChars.
 */
export function chunkText(text: string, maxChars: number): string[] {
  if (text.length <= maxChars) return [text];
  const paragraphs = text.split(/\n{2,}/);
  const chunks: string[] = [];
  let current = '';

  for (const para of paragraphs) {
    const candidate = current ? current + '\n\n' + para : para;
    if (candidate.length <= maxChars) {
      current = candidate;
      continue;
    }
    // Push what we have so far
    if (current) { chunks.push(current); current = ''; }

    // Paragraph itself is too long — split at sentence boundaries
    if (para.length > maxChars) {
      const sentences = para.match(/[^।.!?\n]+[।.!?\n]*/g) || [para];
      for (const sent of sentences) {
        const c2 = current ? current + ' ' + sent : sent;
        if (c2.length <= maxChars) {
          current = c2;
        } else {
          if (current) { chunks.push(current); current = ''; }
          // Sentence itself too long — hard cut
          if (sent.length > maxChars) {
            for (let i = 0; i < sent.length; i += maxChars) {
              chunks.push(sent.slice(i, i + maxChars));
            }
          } else {
            current = sent;
          }
        }
      }
    } else {
      current = para;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

/**
 * Estimate PlayHT credits needed for a text.
 * Basic=1 credit/100chars, Pro=2, Max/cloned=4.
 * Returns { chars, creditsBasic, creditsPro, creditsMax }.
 */
export function estimatePlayHTCredits(text: string): {
  chars: number;
  creditsBasic: number;
  creditsPro: number;
  creditsMax: number;
} {
  const chars = text.length;
  return {
    chars,
    creditsBasic: Math.ceil(chars / 100),
    creditsPro: Math.ceil(chars / 50),
    creditsMax: Math.ceil(chars / 25),
  };
}

const DEFAULT_CONFIG: TtsConfig = {
  provider: 'kokoro',
  keys: {},
  voices: { ...DEFAULT_VOICES },
};

/* ------------------------------------------------------------------ */
/* Config persistence                                                  */
/* ------------------------------------------------------------------ */

export async function getTtsConfig(): Promise<TtsConfig> {
  await connectDB();
  const doc = await Setting.findOne({ name: 'tts' }).lean();
  if (!doc?.value) return { ...DEFAULT_CONFIG };
  const v = doc.value as Partial<TtsConfig>;
  return {
    provider: v.provider || 'kokoro',
    keys: { ...v.keys },
    voices: { ...DEFAULT_VOICES, ...v.voices },
  };
}

export async function setTtsConfig(partial: Partial<TtsConfig>): Promise<TtsConfig> {
  await connectDB();
  const current = await getTtsConfig();
  const merged: TtsConfig = {
    provider: partial.provider || current.provider,
    keys: { ...current.keys, ...partial.keys },
    voices: { ...current.voices, ...partial.voices },
  };
  await Setting.findOneAndUpdate(
    { name: 'tts' },
    { $set: { value: merged } },
    { upsert: true }
  );
  return merged;
}

/* ------------------------------------------------------------------ */
/* Audio duration helper (WAV header or ffprobe fallback)               */
/* ------------------------------------------------------------------ */

async function audioDuration(buf: Buffer, format: string): Promise<number> {
  if (format === 'wav') return wavDurationSeconds(buf);
  // ffprobe for mp3 and other formats
  const tmp = join(tmpdir(), `dur-${randomUUID()}.${format}`);
  await writeFile(tmp, buf);
  try {
    return await new Promise<number>((resolve) => {
      const proc = spawn('ffprobe', [
        '-i', tmp, '-show_entries', 'format=duration',
        '-v', 'quiet', '-of', 'csv=p=0',
      ]);
      let out = '';
      proc.stdout?.on('data', (d: Buffer) => { out += d.toString(); });
      proc.on('close', () => resolve(parseFloat(out.trim()) || 0));
      proc.on('error', () => resolve(0));
    });
  } finally {
    unlink(tmp).catch(() => {});
  }
}

/* ------------------------------------------------------------------ */
/* Provider: Kokoro (existing local)                                   */
/* ------------------------------------------------------------------ */

async function synthKokoro(text: string, voice: string, lang: 'hi' | 'en'): Promise<SynthResult> {
  if (!(await kokoroReachable())) throw new Error('Kokoro TTS is unreachable — start the kokoro-tts container');
  const opts: KokoroSpeechOptions = { voice: voice || (lang === 'hi' ? 'hf_alpha' : 'af_heart'), langCode: lang === 'hi' ? 'h' : 'a' };
  const wav = fixWavHeader(await generateKokoroSpeech(text, opts));
  return { audio: wav, format: 'wav', duration: wavDurationSeconds(wav) };
}

async function voicesKokoro(): Promise<VoiceInfo[]> {
  const ids = await listKokoroVoices();
  return ids.map((id) => ({ id, label: kokoroVoiceLabel(id) }));
}

/* ------------------------------------------------------------------ */
/* Provider: ElevenLabs                                                */
/* ------------------------------------------------------------------ */

async function synthElevenLabs(text: string, voice: string, key: string): Promise<SynthResult> {
  const voiceId = voice || DEFAULT_VOICES.elevenlabs!;
  const res = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${voiceId}`, {
    method: 'POST',
    headers: { 'xi-api-key': key, 'Content-Type': 'application/json', Accept: 'audio/mpeg' },
    body: JSON.stringify({
      text,
      model_id: 'eleven_multilingual_v2',
      voice_settings: { stability: 0.5, similarity_boost: 0.75 },
    }),
  });
  if (!res.ok) throw new Error(`ElevenLabs ${res.status}: ${(await res.text().catch(() => '')).slice(0, 200)}`);
  const buf = Buffer.from(await res.arrayBuffer());
  return { audio: buf, format: 'mp3', duration: await audioDuration(buf, 'mp3') };
}

async function voicesElevenLabs(key: string): Promise<VoiceInfo[]> {
  try {
    const res = await fetch('https://api.elevenlabs.io/v1/voices?show_legacy=true', {
      headers: { 'xi-api-key': key },
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return defaultElevenLabsVoices();
    const data = await res.json();
    const list = (data.voices || []).map((v: any) => ({
      id: v.voice_id, label: v.name,
      lang: (v.labels?.language || v.labels?.accent || '').toLowerCase(),
      gender: v.labels?.gender || '',
    }));
    return list.length ? list : defaultElevenLabsVoices();
  } catch { return defaultElevenLabsVoices(); }
}

function defaultElevenLabsVoices(): VoiceInfo[] {
  return [
    // Hindi
    { id: 'pMsXgVXv3BLzUgSXRplE', label: 'Neerja', lang: 'hindi', gender: 'female' },
    // Premade — female
    { id: '9BWtsMINqrJLrRacOk9x', label: 'Aria — expressive', lang: 'american', gender: 'female' },
    { id: 'EXAVITQu4vr4xnSDxMaL', label: 'Sarah — soft', lang: 'american', gender: 'female' },
    { id: 'FGY2WhTYpPnrIDTdsKH5', label: 'Laura — upbeat', lang: 'american', gender: 'female' },
    { id: 'XB0fDUnXU5powFXDhCwa', label: 'Charlotte — seductive', lang: 'swedish', gender: 'female' },
    { id: 'Xb7hH8MSUJpSbSDYk0k2', label: 'Alice — confident', lang: 'british', gender: 'female' },
    { id: 'XrExE9yKIg1WjnnlVkGX', label: 'Matilda — warm', lang: 'american', gender: 'female' },
    { id: 'cgSgspJ2msm6clMCkdW9', label: 'Jessica — expressive', lang: 'american', gender: 'female' },
    { id: 'pFZP5JQG7iQjIQuC4Bku', label: 'Lily — raspy', lang: 'british', gender: 'female' },
    { id: 'SAz9YHcvj6GT2YYXdXww', label: 'River — confident', lang: 'american', gender: 'nonbinary' },
    { id: '21m00Tcm4TlvDq8ikWAM', label: 'Rachel — calm', lang: 'american', gender: 'female' },
    // Premade — male
    { id: 'CwhRBWXzGAHq8TQ4Fs17', label: 'Roger — confident', lang: 'american', gender: 'male' },
    { id: 'IKne3meq5aSn9XLyUdCD', label: 'Charlie — natural', lang: 'australian', gender: 'male' },
    { id: 'JBFqnCBsd6RMkjVDRZzb', label: 'George — warm', lang: 'british', gender: 'male' },
    { id: 'N2lVS1w4EtoT3dr4eOWO', label: 'Callum — intense', lang: 'transatlantic', gender: 'male' },
    { id: 'TX3LPaxmHKxFdv7VOQHJ', label: 'Liam — articulate', lang: 'american', gender: 'male' },
    { id: 'bIHbv24MWmeRgasZH58o', label: 'Will — friendly', lang: 'american', gender: 'male' },
    { id: 'cjVigY5qzO86Huf0OWal', label: 'Eric — friendly', lang: 'american', gender: 'male' },
    { id: 'nPczCjzI2devNBz1zQrb', label: 'Brian — deep', lang: 'american', gender: 'male' },
    { id: 'pNInz6obpgDQGcFmaJgB', label: 'Adam — deep', lang: 'american', gender: 'male' },
    { id: 'onwK4e9ZLuTAKqWW03F9', label: 'Daniel — authoritative', lang: 'british', gender: 'male' },
    { id: 'ErXwobaYiN019PkySvjV', label: 'Antoni — well-rounded', lang: 'american', gender: 'male' },
    { id: 'VR6AewLTigWG4xSOukaG', label: 'Arnold — crisp', lang: 'american', gender: 'male' },
    { id: 'TxGEqnHWrfWFTfGW9XjX', label: 'Josh — deep', lang: 'american', gender: 'male' },
    { id: 'yoZ06aMxZJJ28mfd3POQ', label: 'Sam — raspy', lang: 'american', gender: 'male' },
  ];
}

/* ------------------------------------------------------------------ */
/* Provider: Gemini TTS (reuses existing Gemini API keys)              */
/* ------------------------------------------------------------------ */

const GEMINI_TTS_MODEL = 'gemini-2.5-flash-preview-tts';

/** Wrap raw PCM (16-bit LE, mono, 24 kHz) in a RIFF/WAV header. */
function pcmToWav(pcm: Buffer, sampleRate = 24000, channels = 1, bitsPerSample = 16): Buffer {
  const byteRate = sampleRate * channels * (bitsPerSample / 8);
  const blockAlign = channels * (bitsPerSample / 8);
  const header = Buffer.alloc(44);
  header.write('RIFF', 0);
  header.writeUInt32LE(36 + pcm.length, 4);
  header.write('WAVE', 8);
  header.write('fmt ', 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);           // PCM
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bitsPerSample, 34);
  header.write('data', 36);
  header.writeUInt32LE(pcm.length, 40);
  return Buffer.concat([header, pcm]);
}

/** Fetch the first usable Gemini API key from the GeminiKey collection. */
async function getFirstGeminiKey(): Promise<string> {
  const { GeminiKey } = await import('@/models/GeminiKey');
  const keys = await GeminiKey.find({ disabled: { $ne: true } }).sort({ createdAt: 1 }).lean();
  const key = (keys as any[])?.[0]?.key;
  if (!key) throw new Error('No Gemini API key configured — add one in /settings');
  return key;
}

async function synthGemini(text: string, voice: string): Promise<SynthResult> {
  const apiKey = await getFirstGeminiKey();
  const { GoogleGenAI } = await import('@google/genai');
  const ai = new GoogleGenAI({ apiKey });

  const voiceName = voice || DEFAULT_VOICES.gemini || 'Kore';
  const res = await ai.models.generateContent({
    model: GEMINI_TTS_MODEL,
    contents: [{ role: 'user', parts: [{ text }] }],
    config: {
      responseModalities: ['AUDIO'],
      speechConfig: {
        voiceConfig: { prebuiltVoiceConfig: { voiceName } },
      },
    },
  });

  const part = res.candidates?.[0]?.content?.parts?.[0];
  const b64 = (part as any)?.inlineData?.data;
  if (!b64) throw new Error('Gemini TTS returned no audio data');

  const pcm = Buffer.from(b64, 'base64');
  const wav = pcmToWav(pcm);
  const duration = pcm.length / (24000 * 2); // 24 kHz, 16-bit mono
  return { audio: wav, format: 'wav', duration: Math.round(duration * 100) / 100 };
}

function voicesGemini(): VoiceInfo[] {
  return [
    { id: 'Kore', label: 'Kore', gender: 'female' },
    { id: 'Puck', label: 'Puck', gender: 'male' },
    { id: 'Charon', label: 'Charon', gender: 'male' },
    { id: 'Zephyr', label: 'Zephyr', gender: 'female' },
    { id: 'Fenrir', label: 'Fenrir', gender: 'male' },
    { id: 'Leda', label: 'Leda', gender: 'female' },
    { id: 'Orus', label: 'Orus', gender: 'male' },
    { id: 'Aoede', label: 'Aoede', gender: 'female' },
    { id: 'Schedar', label: 'Schedar', gender: 'male' },
    { id: 'Gacrux', label: 'Gacrux', gender: 'male' },
    { id: 'Linus', label: 'Linus', gender: 'male' },
    { id: 'Achernar', label: 'Achernar', gender: 'female' },
    { id: 'Despina', label: 'Despina', gender: 'female' },
    { id: 'Algieba', label: 'Algieba', gender: 'male' },
    { id: 'Erinome', label: 'Erinome', gender: 'female' },
    { id: 'Algenib', label: 'Algenib', gender: 'male' },
    { id: 'Rasalgethi', label: 'Rasalgethi', gender: 'male' },
    { id: 'Pulcherrima', label: 'Pulcherrima', gender: 'female' },
    { id: 'Achird', label: 'Achird', gender: 'male' },
    { id: 'Sadachbia', label: 'Sadachbia', gender: 'male' },
    { id: 'Sadaltager', label: 'Sadaltager', gender: 'male' },
    { id: 'Sulafat', label: 'Sulafat', gender: 'female' },
    { id: 'Umbriel', label: 'Umbriel', gender: 'neutral' },
    { id: 'Callirrhoe', label: 'Callirrhoe', gender: 'female' },
    { id: 'Autonoe', label: 'Autonoe', gender: 'female' },
    { id: 'Enceladus', label: 'Enceladus', gender: 'male' },
    { id: 'Iapetus', label: 'Iapetus', gender: 'male' },
    { id: 'Vindemiatrix', label: 'Vindemiatrix', gender: 'female' },
    { id: 'Zubenelgenubi', label: 'Zubenelgenubi', gender: 'male' },
  ];
}

/* ------------------------------------------------------------------ */
/* Provider: Azure Speech                                              */
/* ------------------------------------------------------------------ */

async function synthAzure(text: string, voice: string, key: string, region: string): Promise<SynthResult> {
  const voiceName = voice || 'hi-IN-SwaraNeural';
  const ssml = `<speak version='1.0' xml:lang='hi-IN'><voice name='${voiceName}'>${escapeXml(text)}</voice></speak>`;
  const res = await fetch(`https://${region}.tts.speech.microsoft.com/cognitiveservices/v1`, {
    method: 'POST',
    headers: {
      'Ocp-Apim-Subscription-Key': key,
      'Content-Type': 'application/ssml+xml',
      'X-Microsoft-OutputFormat': 'audio-16khz-128kbitrate-mono-mp3',
    },
    body: ssml,
  });
  if (!res.ok) throw new Error(`Azure Speech ${res.status}: ${(await res.text().catch(() => '')).slice(0, 200)}`);
  const buf = Buffer.from(await res.arrayBuffer());
  return { audio: buf, format: 'mp3', duration: await audioDuration(buf, 'mp3') };
}

function escapeXml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function voicesAzure(): VoiceInfo[] {
  return [
    { id: 'hi-IN-SwaraNeural', label: 'Swara (Hindi female)', lang: 'hi', gender: 'female' },
    { id: 'hi-IN-MadhurNeural', label: 'Madhur (Hindi male)', lang: 'hi', gender: 'male' },
    { id: 'hi-IN-AnanyaNeural', label: 'Ananya (Hindi female)', lang: 'hi', gender: 'female' },
    { id: 'hi-IN-AaravNeural', label: 'Aarav (Hindi male)', lang: 'hi', gender: 'male' },
    { id: 'en-IN-NeerjaNeural', label: 'Neerja (English-India female)', lang: 'en', gender: 'female' },
    { id: 'en-IN-PrabhatNeural', label: 'Prabhat (English-India male)', lang: 'en', gender: 'male' },
  ];
}

/* ------------------------------------------------------------------ */
/* Provider: OpenAI TTS                                                */
/* ------------------------------------------------------------------ */

async function synthOpenAI(text: string, voice: string, key: string): Promise<SynthResult> {
  const v = voice || 'alloy';
  const res = await fetch('https://api.openai.com/v1/audio/speech', {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: 'tts-1', voice: v, input: text, response_format: 'mp3' }),
  });
  if (!res.ok) throw new Error(`OpenAI TTS ${res.status}: ${(await res.text().catch(() => '')).slice(0, 200)}`);
  const buf = Buffer.from(await res.arrayBuffer());
  return { audio: buf, format: 'mp3', duration: await audioDuration(buf, 'mp3') };
}

function voicesOpenAI(): VoiceInfo[] {
  return [
    { id: 'alloy', label: 'Alloy', gender: 'neutral' },
    { id: 'echo', label: 'Echo', gender: 'male' },
    { id: 'fable', label: 'Fable', gender: 'male' },
    { id: 'onyx', label: 'Onyx', gender: 'male' },
    { id: 'nova', label: 'Nova', gender: 'female' },
    { id: 'shimmer', label: 'Shimmer', gender: 'female' },
  ];
}

/* ------------------------------------------------------------------ */
/* Provider: PlayHT (new API — playht.co)                              */
/* ------------------------------------------------------------------ */

const PLAYHT_API = 'https://playht.co/api/v1';

async function synthPlayHT(text: string, voice: string, apiKey: string): Promise<SynthResult> {
  let v = voice || '';
  let voiceSource = '';
  const headers = {
    Authorization: `Bearer ${apiKey}`,
    'Content-Type': 'application/json',
  };

  // Voice stored as "source:id" (e.g. "clone:abc123") — split it
  if (v.includes(':') && !v.startsWith('s3://')) {
    const parts = v.split(':', 2);
    voiceSource = parts[0];
    v = parts[1];
  }

  // If no voice set or stored voice is old-format (s3://...), resolve a real canonical_id
  if (!v || v.startsWith('s3://')) {
    const voices = await voicesPlayHT(apiKey);
    if (voices.length) { v = voices[0].id; voiceSource = voices[0].source || ''; }
    if (!v || v.startsWith('s3://') || v === 'default') {
      throw new Error('PlayHT: no valid voice_id — select a voice in /settings or check your API key');
    }
  }

  const ttsBody: Record<string, any> = { text, voice_id: v, output_format: 'mp3' };
  if (voiceSource) ttsBody.voice_source = voiceSource;

  // Submit TTS job — async, returns task_id or job_id
  const submitRes = await fetch(`${PLAYHT_API}/tts`, {
    method: 'POST',
    headers,
    body: JSON.stringify(ttsBody),
  });
  if (!submitRes.ok) {
    const errBody = await submitRes.text().catch(() => '');
    if (submitRes.status === 402) {
      throw new Error(
        `PlayHT: insufficient credits on playht.co — check the balance for this API key at playht.co/app/api-keys. ` +
        `Note: play.ht and playht.co are separate platforms with separate credit pools.`
      );
    }
    throw new Error(`PlayHT ${submitRes.status}: ${errBody.slice(0, 300)}`);
  }
  const submitData = await submitRes.json();
  const body = submitData.body || submitData;
  const taskId = body.task_id;
  const jobId = body.job_id;

  if (!taskId && !jobId) {
    throw new Error(`PlayHT returned no task/job id: ${JSON.stringify(body).slice(0, 200)}`);
  }

  // Poll for completion — task_id uses /tts-poll/, job_id uses /tts-job/
  const pollUrl = taskId
    ? `${PLAYHT_API}/tts-poll/${taskId}`
    : `${PLAYHT_API}/tts-job/${jobId}`;

  const deadline = Date.now() + 60_000; // 60s timeout
  let audioUrl = '';
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 1500));
    const pollRes = await fetch(pollUrl, { headers });
    if (!pollRes.ok) continue;
    const pollData = await pollRes.json();
    const pollBody = pollData.body || pollData;
    if (pollBody.status === 'complete' || pollBody.status === 'done' || pollBody.audio_url) {
      audioUrl = pollBody.audio_url || pollBody.url || '';
      break;
    }
    if (pollBody.status === 'failed' || pollBody.status === 'error') {
      if (pollBody.error === 'insufficient_credits' || pollBody.message?.includes('credits')) {
        throw new Error(
          `PlayHT: insufficient credits on playht.co — check the balance for this API key at playht.co/app/api-keys. ` +
          `Note: play.ht and playht.co are separate platforms with separate credit pools.`
        );
      }
      throw new Error(`PlayHT job failed: ${pollBody.error || pollBody.message || 'unknown'}`);
    }
  }

  if (!audioUrl) throw new Error('PlayHT timed out waiting for audio (60s)');

  // Download the audio
  const audioRes = await fetch(audioUrl);
  if (!audioRes.ok) throw new Error(`PlayHT audio download failed: ${audioRes.status}`);
  const buf = Buffer.from(await audioRes.arrayBuffer());
  return { audio: buf, format: 'mp3', duration: await audioDuration(buf, 'mp3') };
}

async function voicesPlayHT(apiKey: string): Promise<VoiceInfo[]> {
  const headers = { Authorization: `Bearer ${apiKey}` };
  const all: VoiceInfo[] = [];

  // Cloned voices first
  try {
    const res = await fetch(`${PLAYHT_API}/voices?source=clone`, {
      headers,
      signal: AbortSignal.timeout(10000),
    });
    if (res.ok) {
      const data = await res.json();
      const list = data.body?.voices || data.voices || [];
      for (const v of list) {
        all.push({
          id: v.canonical_id || v.id,
          label: `${v.name || 'Cloned'} (cloned)`,
          lang: v.language || 'hi',
          gender: v.gender || '',
          source: 'clone',
        });
      }
    }
  } catch { /* cloned voices endpoint failed */ }

  // Stock voices
  try {
    const res = await fetch(`${PLAYHT_API}/voices?source=signature&page_size=30`, {
      headers,
      signal: AbortSignal.timeout(10000),
    });
    if (res.ok) {
      const data = await res.json();
      const list = data.body?.voices || data.voices || [];
      for (const v of list) {
        all.push({
          id: v.canonical_id || v.id,
          label: v.name || v.canonical_id,
          lang: v.language || '',
          gender: v.gender || '',
          source: v.voice_source || 'signature',
        });
      }
    }
  } catch { /* stock voices endpoint failed */ }

  return all.length ? all : defaultPlayHTVoices();
}

function defaultPlayHTVoices(): VoiceInfo[] {
  return [
    { id: 'default', label: 'Default voice (API key needed to list voices)' },
  ];
}

/* ------------------------------------------------------------------ */
/* Provider: Edge TTS (free — Microsoft read-aloud endpoint)           */
/* ------------------------------------------------------------------ */

const EDGE_TTS_TOKEN = '6A5AA1D4EAFF4E9FB37E23D68491D6F4';
const EDGE_VOICES_URL = `https://speech.platform.bing.com/consumer/speech/synthesize/readaloud/voices/list?trustedclienttoken=${EDGE_TTS_TOKEN}`;

// The Edge TTS WebSocket endpoint requires a Sec-MS-GEC token built from a
// proprietary CS64+SHA256 variant — rather than porting the obfuscated DRM
// math, we shell out to the maintained `edge-tts` Python package
// (`pip install edge-tts`), same pattern as ffmpeg/ffprobe calls.
let edgeAvailable: boolean | null = null;
function edgeTtsAvailable(): Promise<boolean> {
  if (edgeAvailable !== null) return Promise.resolve(edgeAvailable);
  return new Promise((resolve) => {
    const proc = spawn('python', ['-m', 'edge_tts', '--version']);
    proc.on('error', () => { edgeAvailable = false; resolve(false); });
    proc.on('close', (code) => { edgeAvailable = code === 0; resolve(edgeAvailable); });
    setTimeout(() => { try { proc.kill(); } catch {} if (edgeAvailable === null) { edgeAvailable = false; resolve(false); } }, 10_000);
  });
}

function runEdgeTts(textFile: string, voice: string, outFile: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const proc = spawn('python', [
      '-m', 'edge_tts',
      '--file', textFile,
      '--voice', voice,
      '--write-media', outFile,
      '--no-progress',
    ]);
    let stderr = '';
    proc.stderr.on('data', (d) => { stderr += d; });
    proc.on('error', () =>
      reject(new Error('Edge TTS needs Python + edge-tts installed: pip install edge-tts'))
    );
    proc.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`edge-tts failed (exit ${code}): ${stderr.trim().slice(-300)}`));
    });
  });
}

async function synthEdge(text: string, voice: string): Promise<SynthResult> {
  const v = voice || DEFAULT_VOICES.edge!;
  const base = join(tmpdir(), `edge-${randomUUID()}`);
  const textFile = `${base}.txt`;
  const outFile = `${base}.mp3`;
  await writeFile(textFile, text, 'utf-8');
  try {
    await runEdgeTts(textFile, v, outFile);
    const audio = await readFile(outFile);
    const duration = await audioDuration(audio, 'mp3');
    return { audio, format: 'mp3', duration };
  } finally {
    await unlink(textFile).catch(() => {});
    await unlink(outFile).catch(() => {});
  }
}

async function voicesEdge(): Promise<VoiceInfo[]> {
  try {
    const res = await fetch(EDGE_VOICES_URL, { signal: AbortSignal.timeout(10000) });
    if (!res.ok) return defaultEdgeVoices();
    const data = await res.json();
    const list = (Array.isArray(data) ? data : [])
      .filter((v: any) => v.Locale?.startsWith('hi') || v.Locale?.startsWith('en'))
      .map((v: any) => ({
        id: v.ShortName,
        label: `${v.ShortName?.replace('Neural', '') || v.ShortName}`,
        lang: (v.Locale || '').split('-')[0],
        gender: v.Gender?.toLowerCase() || '',
      }));
    return list.length ? list : defaultEdgeVoices();
  } catch { return defaultEdgeVoices(); }
}

function defaultEdgeVoices(): VoiceInfo[] {
  return [
    { id: 'hi-IN-SwaraNeural', label: 'Swara (Hindi female)', lang: 'hi', gender: 'female' },
    { id: 'hi-IN-MadhurNeural', label: 'Madhur (Hindi male)', lang: 'hi', gender: 'male' },
    { id: 'hi-IN-AnanyaNeural', label: 'Ananya (Hindi female)', lang: 'hi', gender: 'female' },
    { id: 'hi-IN-AaravNeural', label: 'Aarav (Hindi male)', lang: 'hi', gender: 'male' },
    { id: 'en-IN-NeerjaNeural', label: 'Neerja (English-India female)', lang: 'en', gender: 'female' },
    { id: 'en-IN-PrabhatNeural', label: 'Prabhat (English-India male)', lang: 'en', gender: 'male' },
    { id: 'en-US-AriaNeural', label: 'Aria (US female)', lang: 'en', gender: 'female' },
    { id: 'en-US-GuyNeural', label: 'Guy (US male)', lang: 'en', gender: 'male' },
    { id: 'en-US-ChristopherNeural', label: 'Christopher (US male)', lang: 'en', gender: 'male' },
    { id: 'en-US-EricNeural', label: 'Eric (US male)', lang: 'en', gender: 'male' },
  ];
}

/* ------------------------------------------------------------------ */
/* Unified interface                                                   */
/* ------------------------------------------------------------------ */

/** Synthesize text with the given (or active) provider. */
export async function synthesize(
  text: string,
  opts: { provider?: TtsProvider; voice?: string; lang?: 'hi' | 'en'; config?: TtsConfig } = {}
): Promise<SynthResult> {
  const cfg = opts.config || await getTtsConfig();
  const provider = opts.provider || cfg.provider;
  const lang = opts.lang || 'hi';
  const voice = opts.voice || cfg.voices[provider] || '';

  switch (provider) {
    case 'kokoro':
      return synthKokoro(text, voice, lang);

    case 'gemini':
      return synthGemini(text, voice);

    case 'elevenlabs': {
      const key = cfg.keys.elevenlabs;
      if (!key) throw new Error('ElevenLabs API key not configured — add it in /settings');
      return synthElevenLabs(text, voice, key);
    }
    case 'azure': {
      const key = cfg.keys.azure;
      const region = cfg.keys.azureRegion || 'eastus';
      if (!key) throw new Error('Azure Speech key not configured — add it in /settings');
      return synthAzure(text, voice, key, region);
    }
    case 'openai': {
      const key = cfg.keys.openai;
      if (!key) throw new Error('OpenAI API key not configured — add it in /settings');
      return synthOpenAI(text, voice, key);
    }
    case 'playht': {
      const apiKey = cfg.keys.playhtApiKey;
      if (!apiKey) throw new Error('PlayHT API key not configured — add it in /settings');
      return synthPlayHT(text, voice, apiKey);
    }
    case 'edge':
      return synthEdge(text, voice);
    default:
      throw new Error(`Unknown TTS provider: ${provider}`);
  }
}

/** List voices for the given (or active) provider. */
export async function listVoices(
  provider?: TtsProvider,
  config?: TtsConfig
): Promise<VoiceInfo[]> {
  const cfg = config || await getTtsConfig();
  const p = provider || cfg.provider;

  switch (p) {
    case 'kokoro':
      return voicesKokoro();
    case 'gemini':
      return voicesGemini();
    case 'elevenlabs':
      return cfg.keys.elevenlabs ? voicesElevenLabs(cfg.keys.elevenlabs) : defaultElevenLabsVoices();
    case 'azure':
      return voicesAzure();
    case 'openai':
      return voicesOpenAI();
    case 'playht':
      return cfg.keys.playhtApiKey
        ? voicesPlayHT(cfg.keys.playhtApiKey)
        : defaultPlayHTVoices();
    case 'edge':
      return voicesEdge();
    default:
      return [];
  }
}

/** Check whether a provider is usable right now (key set + reachable). */
export async function providerReady(provider?: TtsProvider, config?: TtsConfig): Promise<boolean> {
  const cfg = config || await getTtsConfig();
  const p = provider || cfg.provider;
  switch (p) {
    case 'kokoro': return kokoroReachable();
    case 'gemini': {
      const { geminiConfigured } = await import('@/lib/gemini');
      return geminiConfigured();
    }
    case 'elevenlabs': return !!cfg.keys.elevenlabs;
    case 'azure': return !!(cfg.keys.azure && cfg.keys.azureRegion);
    case 'openai': return !!cfg.keys.openai;
    case 'playht': return !!cfg.keys.playhtApiKey;
    case 'edge': return edgeTtsAvailable(); // No API key, but needs Python + edge-tts
    default: return false;
  }
}
