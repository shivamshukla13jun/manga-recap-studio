import type { CameraPreset } from '@/lib/video/camera';

/* ------------------------------------------------------------------ */
/* Situation-aware FX picker — reads the scene's narration (Hinglish /  */
/* English) and picks camera motion, overlay FX and transition to fit. */
/* ------------------------------------------------------------------ */

export type Mood = 'action' | 'sad' | 'mystery' | 'heroic' | 'calm' | 'dramatic';

export interface MoodPick {
  mood: Mood;
  /** scene.effects — camera shake/pulse etc. */
  effects: string;
  /** scene.visualEffect — overlay look */
  visualEffect: string;
  /** scene.transition — how the NEXT scene enters */
  transition: string;
  /** camera preset id for presetCamera() */
  camera: CameraPreset;
}

/* Keyword sets — Hindi (Devanagari), Hinglish transliteration and English */
const KW: Record<Mood, string[]> = {
  action: [
    'fight', 'attack', 'punch', 'kill', 'blast', 'war', 'battle', 'slash', 'sword', 'power',
    'smash', 'roar', 'scream', 'run', 'chase', 'strike', 'fight', 'dodge', 'explod',
    'मार', 'लड़', 'हमला', 'ताकत', 'दौड़', 'युद्ध', 'वार', 'चीख', 'धमाका', 'तलवार', 'मुक्का',
  ],
  sad: [
    'dead', 'death', 'cry', 'tear', 'alone', 'lost', 'goodbye', 'sad', 'miss', 'pain',
    'sacrifice', 'grave', 'funeral', 'last', 'never', 'sorry',
    'मर', 'मौत', 'रो', 'आंसू', 'अकेल', 'दर्द', 'अंतिम', 'कुर्बान', 'खो', 'बिछड़', 'कभी नहीं',
  ],
  mystery: [
    'secret', 'shadow', 'dark', 'hidden', 'mystery', 'whisper', 'strange', 'unknown',
    'creepy', 'danger', 'eyes', 'watch', 'silence', 'plan', 'behind', 'truth', 'lie',
    'राज़', 'रहस्य', 'छाया', 'अंधेर', 'खतर', 'छुप', 'सच', 'झूठ', 'आवाज़', 'सन्नाटा', 'निगरानी',
  ],
  heroic: [
    'king', 'win', 'victory', 'hero', 'strong', 'unstoppable', 'save', 'protect',
    'level up', 'awaken', 'rise', 'destiny', 'legend', 'boss', 'power up', 'transform',
    'जीत', 'विजय', 'हीरो', 'मज़बूत', 'बचा', 'रक्षा', 'किंग', 'किस्मत', 'उठ', 'ताकतवर', 'अवतार',
  ],
  calm: [
    'walk', 'talk', 'meet', 'smile', 'friend', 'eat', 'sleep', 'morning', 'home',
    'village', 'school', 'quiet', 'normal', 'day', 'sit', 'look', 'tell', 'ask', 'think',
    'चल', 'बात', 'मिल', 'मुस्कान', 'दोस्त', 'खा', 'सो', 'सुबह', 'घर', 'गांव', 'शांत', 'दिन', 'सोच',
  ],
  dramatic: [], // fallback — treated below
};

/* Weights tuned per mood → the exact look combo */
const LOOK: Record<Mood, { effects: string; visualEffect: string; transition: string; camera: CameraPreset }> = {
  action:   { effects: 'shake',        visualEffect: 'speed-lines',     transition: 'whip-pan',   camera: 'zoom-in' },
  sad:      { effects: 'float',        visualEffect: 'rain',            transition: 'fade',       camera: 'crane-down' },
  mystery:  { effects: 'breathe',      visualEffect: 'vignette',        transition: 'dissolve',   camera: 'dolly-in' },
  heroic:   { effects: 'zoom-pulse',   visualEffect: 'bloom',           transition: 'cross-zoom', camera: 'zoom-in' },
  calm:     { effects: 'breathe',      visualEffect: 'none',            transition: 'fade',       camera: 'read-down' },
  dramatic: { effects: 'heartbeat',    visualEffect: 'letterbox',       transition: 'cross-zoom', camera: 'dolly-in' },
};

/**
 * Score each mood by keyword hits in the narration. Neutral/low-signal text
 * falls to 'calm'; a strong mixed signal (action+heroic etc.) → 'dramatic'.
 */
export function detectSceneMood(text: string): Mood {
  const t = ` ${(text || '').toLowerCase()} `;
  if (!t.trim()) return 'calm';
  const score = (words: string[]) =>
    words.reduce((n, w) => n + (t.includes(w) ? 1 : 0), 0);

  const scores: [Mood, number][] = (Object.keys(KW) as Mood[])
    .filter((m) => m !== 'dramatic')
    .map((m) => [m, score(KW[m])]);
  scores.sort((a, b) => b[1] - a[1]);

  const [top, second] = scores;
  if (top[1] === 0) return 'calm';
  // Two close but different signals → the clash itself is dramatic
  if (second[1] > 0 && top[1] - second[1] <= 1 && top[1] >= 2) return 'dramatic';
  return top[0];
}

/** Everything needed to patch a scene so it looks right for its mood. */
export function moodPickFor(text: string): MoodPick {
  const mood = detectSceneMood(text);
  return { mood, ...LOOK[mood] };
}
