/**
 * Hindi translation — AI only (Gemini or Ollama via lib/ai.ts).
 *
 * EN → HI prefers the active AI provider picked in /settings (falls back to
 * the other provider): natural conversational Hindi the way people actually
 * speak in Mumbai — Hinglish loanwords transliterated into Devanagari, no
 * literary Hindi, untranslatable names/words left as-is.
 */

import { generateAIText, aiConfigured } from '@/lib/ai';

/** Translation requires a configured AI provider (Gemini key or Ollama). */
export function canTranslate(): Promise<boolean> {
  return aiConfigured();
}

/**
 * EN → HI via the active AI provider (Gemini or Ollama, picked in Settings):
 * natural conversational Hindi the way people actually speak in Mumbai —
 * casual friend-to-friend speech, Hinglish loanwords kept in Devanagari, and
 * anything that would sound forced in pure Hindi left untranslated.
 */
async function translateHindiWithAI(text: string): Promise<string> {
  const prompt = `You translate webtoon/manga dialogue for Hindi-speaking viewers. Rewrite the English text as natural, everyday Hindi the way people actually talk in Mumbai — casual, conversational, friend-to-friend speech (e.g. "क्या कर रहा है?", "कैसा है भाई?", "अरे चल चल जल्दी!", "मत कर ऐसा").

Rules:
- Output Devanagari script only.
- Spoken Hinglish flavour: everyday English loanwords stay as spoken, transliterated into Devanagari — "attack" → "अटैक", "plan" → "प्लान", "time" → "टाइम", "level" → "लेवल", "training" → "ट्रेनिंग".
- NO formal or literary Hindi — avoid words like अत्यंत, कृपया, अवसर, वर्तमान; say बहुत, भाई, मौका, अभी.
- If a word has no natural Hindi equivalent or would sound forced (character names, places, powers, technique names, brand/foreign words), do NOT translate it — keep it transliterated in Devanagari exactly as it's said (e.g. "Iron Fist" → "आयरन फिस्ट").
- Match the emotion and tone of each line — shouting, whispering, sarcasm, fear, excitement.
- Keep sentence order, line breaks, ellipses and punctuation.
- Output ONLY the Hindi text. No notes, no explanations.

Text:
${text}`;

  return generateAIText(prompt);
}

/** Translate text between EN and HI via the active AI provider. */
export async function translateText(text: string, target: 'hi' | 'en' = 'hi'): Promise<string> {
  const clean = text.trim();
  if (!clean) return '';
  if (!(await aiConfigured())) {
    throw new Error('No AI provider configured — add a Gemini key or start Ollama (see /settings)');
  }

  if (target === 'hi') return translateHindiWithAI(clean);

  const prompt = `Translate the following Hindi text to natural English. Keep names transliterated, match the tone, output ONLY the English text.\n\nText:\n${clean}`;
  return generateAIText(prompt);
}
