/**
 * Scene ↔ narration alignment. A vision model (Ollama or Gemini — the active
 * provider first, the other as fallback) reads ONE detected scene: its speech
 * bubbles and what is happening. Narration is then written from THAT scene's
 * own dialogue + picture, with the chapter story only as plot context — so
 * what the narrator says always matches what is on screen.
 */
import { getAiProvider } from '@/lib/ai';
import { generateWithGeminiImage } from '@/lib/gemini';
import { generateWithOllamaVision } from '@/lib/ollama';

export interface SceneSeen {
  /** Speech bubbles / captions in reading order ('' when none). */
  text: string;
  /** One plain sentence: who is shown and what is happening. */
  action: string;
}

const SEE_PROMPT = `Look at this comic scene. Answer in exactly this format and nothing else:
TEXT: <every speech bubble, thought and caption in reading order, one per line — or NONE if there is no text>
ACTION: <one plain English sentence: who is shown and what is happening>`;

export function parseSceneSeen(raw: string): SceneSeen {
  const clean = raw.replace(/\*\*/g, '').trim();
  const t = clean.match(/TEXT:\s*([\s\S]*?)(?:\n\s*ACTION:|$)/i);
  const a = clean.match(/ACTION:\s*([\s\S]*)$/i);
  let text = (t?.[1] || '').trim();
  if (/^\W*(none|no text)\W*$/i.test(text)) text = '';
  return { text, action: (a?.[1] || (t ? '' : clean)).trim().split('\n')[0] };
}

export async function describeScene(jpeg: Buffer): Promise<SceneSeen> {
  const b64 = jpeg.toString('base64');
  const runners = {
    ollama: () => generateWithOllamaVision(SEE_PROMPT, [b64]),
    gemini: () => generateWithGeminiImage(SEE_PROMPT, jpeg),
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
