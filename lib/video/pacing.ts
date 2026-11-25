/**
 * Scene pacing - how long a normal narrator needs to say a scene's text.
 * Calm explainer-video Hindi runs at roughly 2.3 words per second; a short
 * lead-in/out is added so the voice never touches the cut.
 */
export const NARRATION_WORDS_PER_SECOND = 2.3;
export const MIN_SCENE_SECONDS = 2.5;
export const MAX_SCENE_SECONDS = 40;
/** A detected scene needs at least this many words, otherwise neighbours merge. */
export const MIN_WORDS_PER_SCENE = 6;

export const countWords = (text?: string | null) => (text || '').split(/\s+/).filter(Boolean).length;

/** Seconds to speak `text`, rounded up to the nearest 0.5s. */
export function narrationSeconds(text?: string | null): number {
  const words = countWords(text);
  if (!words) return MIN_SCENE_SECONDS;
  const sec = words / NARRATION_WORDS_PER_SECOND + 0.6;
  return Math.min(MAX_SCENE_SECONDS, Math.max(MIN_SCENE_SECONDS, Math.ceil(sec * 2) / 2));
}
