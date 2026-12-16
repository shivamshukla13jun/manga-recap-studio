import { spawn } from 'child_process';
import { readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';
import { uploadFile, getFileBuffer } from '@/lib/minio';

/* ------------------------------------------------------------------ */
/* Built-in background-music presets — synthesized with ffmpeg lavfi,  */
/* cached in MinIO at settings/bgm-preset-<id>.wav                     */
/* ------------------------------------------------------------------ */

export interface BgmPreset {
  id: string;
  label: string;
  hint: string;
  /** ffmpeg lavfi audio source expression */
  src: string;
  /** post filter chain applied to the source */
  filter: string;
}

export const BGM_PRESETS: BgmPreset[] = [
  {
    id: 'ambient-pad',
    label: 'Ambient Pad',
    hint: 'Soft warm drone — the safest all-rounder, hides hiss & breaths well',
    src: "aevalsrc=0.35*sin(2*PI*110*t)+0.25*sin(2*PI*164.8*t)+0.2*sin(2*PI*220*t)+0.15*sin(2*PI*329.6*t)*sin(2*PI*0.25*t):s=44100:d=30",
    filter: 'tremolo=f=0.35:d=0.4,lowpass=f=900,aecho=0.7:0.5:40|60:0.35|0.2,volume=0.8',
  },
  {
    id: 'dark-drone',
    label: 'Dark Drone',
    hint: 'Low brooding tension — fits mystery/fight chapters, masks room rumble',
    src: "aevalsrc=0.4*sin(2*PI*55*t)+0.3*sin(2*PI*82.4*t)+0.2*sin(2*PI*110*t)+0.12*sin(2*PI*164.8*t)*sin(2*PI*0.13*t):s=44100:d=30",
    filter: 'tremolo=f=0.22:d=0.5,lowpass=f=650,aecho=0.7:0.6:60|90:0.4|0.25,volume=0.85',
  },
  {
    id: 'cinematic-pulse',
    label: 'Cinematic Pulse',
    hint: 'Slow heartbeat under a pad — energy without a beat distracting the voice',
    src: "aevalsrc=0.3*sin(2*PI*98*t)+0.2*sin(2*PI*147*t)+0.22*sin(2*PI*49*t)*pow(0.5+0.5*sin(2*PI*0.9*t)\\,6):s=44100:d=30",
    filter: 'lowpass=f=800,aecho=0.65:0.5:50|80:0.3|0.2,volume=0.85',
  },
  {
    id: 'soft-keys',
    label: 'Soft Keys',
    hint: 'Gentle repeating notes — calm/sad scenes, keeps voice clearly on top',
    src: "aevalsrc=0.3*sin(2*PI*261.6*t)*exp(-mod(t\\,4)*1.2)+0.25*sin(2*PI*329.6*t)*exp(-mod(t+1\\,4)*1.2)+0.22*sin(2*PI*392*t)*exp(-mod(t+2\\,4)*1.2)+0.2*sin(2*PI*523.2*t)*exp(-mod(t+3\\,4)*1.2):s=44100:d=30",
    filter: 'lowpass=f=2500,aecho=0.7:0.6:90|140:0.35|0.25,volume=0.9',
  },
];

/** Object key a preset is cached under. */
const presetKey = (id: string) => `settings/bgm-preset-${id}.wav`;

function renderPreset(p: BgmPreset, outPath: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const proc = spawn('ffmpeg', [
      '-hide_banner', '-y', '-f', 'lavfi', '-i', p.src,
      '-af', `${p.filter},afade=t=in:d=0.5,afade=t=out:st=29:d=1`,
      '-ac', '2', outPath,
    ]);
    let err = '';
    proc.stderr?.on('data', (d: Buffer) => { err += d.toString(); });
    proc.on('close', (c) => (c === 0 ? resolve() : reject(new Error(`ffmpeg ${c}: ${err.slice(-300)}`))));
    proc.on('error', reject);
  });
}

/**
 * Return the preset's audio. Generates + caches it in MinIO on first use.
 * Returns { objectKey, buffer } — buffer is the wav bytes for immediate use.
 */
export async function ensurePresetFile(presetId: string): Promise<{ objectKey: string; buffer: Buffer }> {
  const preset = BGM_PRESETS.find((p) => p.id === presetId);
  if (!preset) throw new Error(`Unknown preset '${presetId}'`);
  const key = presetKey(presetId);
  const existing = await getFileBuffer(key).catch(() => null);
  if (existing?.length) return { objectKey: key, buffer: existing };

  const tmp = join(tmpdir(), `bgm-${presetId}-${randomUUID()}.wav`);
  try {
    await renderPreset(preset, tmp);
    const buffer = await readFile(tmp);
    const stored = await uploadFile(buffer, key, `bgm-preset-${presetId}.wav`, 'audio/wav');
    return { objectKey: stored.objectKey, buffer };
  } finally {
    unlink(tmp).catch(() => {});
  }
}
