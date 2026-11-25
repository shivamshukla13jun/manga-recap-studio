/**
 * Scene ↔ narration alignment. A vision model (Ollama or Gemini — the active
 * provider first, the other as fallback) reads ONE detected scene: its speech
 * bubbles, what is happening, and which known characters appear. Narration is
 * then written from THAT scene's own dialogue + picture, with the chapter
 * story only as plot context — so what the narrator says always matches
 * what is on screen.
 */
import { getAiProvider } from '@/lib/ai';
import { generateWithGeminiImage } from '@/lib/gemini';
import { generateWithOllamaVision } from '@/lib/ollama';

export interface SceneSeen {
  /** Speech bubbles / captions in reading order ('' when none). */
  text: string;
  /** One plain sentence: who is shown and what is happening. */
  action: string;
  /** Known characters recognised in the scene. */
  characters: string[];
  /** Description of anyone shown who is not a known character. */
  newCharacters: string;
}

const seePrompt = (known: string) =>
  [
    'Look at this comic scene. Answer in exactly this format and nothing else:',
    'TEXT: <every speech bubble, thought and caption in reading order, one per line - or NONE if there is no text>',
    'ACTION: <one plain English sentence: who is shown and what is happening>',
    'CHARACTERS: <comma-separated names of the KNOWN characters below who appear in this scene - or NONE>',
    'NEW: <short description of any shown character who is NOT in the known list - or NONE>',
    'Rule: only put a name in CHARACTERS if it is in the known list. Never invent names - an unnamed character belongs in NEW as a description (e.g. "boy with black spiky hair").',
    '',
    known
      ? `Known characters (match by appearance and by names in the dialogue):\n${known}`
      : '(There are no known characters yet.)',
  ].join('\n');

const none = (v: string) => (/^\W*(none|no text|n\/a)\W*$/i.test(v.trim()) ? '' : v.trim());

const KEYS = ['TEXT', 'ACTION', 'CHARACTERS', 'NEW'];

/** Split "KEY: value" blocks (value may span lines) into a map. */
function readFields(raw: string): Record<string, string> {
  const out: Record<string, string> = {};
  let key = '';
  for (const line of raw.replace(/\*\*/g, '').split('\n')) {
    const m = line.match(new RegExp(`^\\s*(${KEYS.join('|')})\\s*:\\s*(.*)$`, 'i'));
    if (m) {
      key = m[1].toUpperCase();
      out[key] = m[2];
    } else if (key) {
      out[key] += '\n' + line;
    }
  }
  return out;
}

export function parseSceneSeen(raw: string): SceneSeen {
  const f = readFields(raw);
  const hasKeys = Object.keys(f).length > 0;
  return {
    text: none(f.TEXT || ''),
    action: (f.ACTION || (hasKeys ? '' : raw)).trim().split('\n')[0].trim(),
    characters: none(f.CHARACTERS || '')
      .split(/[,،\n]/)
      .map((x) => x.trim())
      .filter(Boolean),
    newCharacters: none(f.NEW || ''),
  };
}

export async function describeScene(jpeg: Buffer, knownCharacters = ''): Promise<SceneSeen> {
  const b64 = jpeg.toString('base64');
  const prompt = seePrompt(knownCharacters);
  const runners = {
    ollama: () => generateWithOllamaVision(prompt, [b64]),
    gemini: () => generateWithGeminiImage(prompt, jpeg),
  };
  const order = (await getAiProvider()) === 'ollama' ? (['ollama', 'gemini'] as const) : (['gemini', 'ollama'] as const);
  let lastErr: any = new Error('No vision-capable provider produced a result');
  for (const p of order) {
    try {
      const out = (await runners[p]()).trim();
      if (out) return parseSceneSeen(out);
    } catch (e: any) {
      lastErr = e;
      console.warn(`[sceneAlign] ${p} vision failed:`, e?.message || e);
    }
  }
  throw lastErr;
}
