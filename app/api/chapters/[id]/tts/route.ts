import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Scene } from '@/models/Scene';
import { uploadFile, deleteFile } from '@/lib/minio';
import { synthesize, getTtsConfig, providerReady, TTS_MAX_CHARS, chunkText, estimatePlayHTCredits } from '@/lib/tts';
import { countWords } from '@/lib/video/pacing';
import { spawn } from 'child_process';
import { writeFile, unlink, readFile, mkdir } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomUUID } from 'crypto';

export const dynamic = 'force-dynamic';

/**
 * POST /api/chapters/[id]/tts — batch TTS for all scenes in ONE request.
 * Joins all scene narrations → single synthesize() call → ffmpeg splits
 * the audio into per-scene segments → uploads each to MinIO.
 *
 * Body: { lang?: 'hi' | 'en', voice?: string, overwrite?: boolean }
 */
export async function POST(req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const workDir = join(tmpdir(), `chapter-tts-${randomUUID()}`);
  try {
    const { id: chapterId } = await params;
    const body = await req.json().catch(() => ({}));
    const lang: 'hi' | 'en' = body.lang === 'en' ? 'en' : 'hi';
    const overwrite = !!body.overwrite;

    await connectDB();
    const scenes = await Scene.find({ chapterId, status: { $ne: 'deleted' } }).sort({ order: 1 });
    if (!scenes.length) {
      return NextResponse.json({ success: false, error: 'No scenes found' }, { status: 404 });
    }

    // Filter scenes that have narration and optionally skip those with existing audio
    const speakable = scenes.filter((s) => {
      const text = (lang === 'hi' ? s.narrationHi : s.narration)?.trim();
      return !!text;
    });
    const targets = overwrite ? speakable : speakable.filter((s) => !s.audio?.url);
    if (!targets.length) {
      return NextResponse.json({
        success: true,
        data: { generated: 0, total: speakable.length, message: 'All scenes already have audio' },
      });
    }

    // Check provider readiness
    const cfg = await getTtsConfig();
    const voice = typeof body.voice === 'string' && body.voice.trim() ? body.voice.trim() : undefined;
    if (!(await providerReady(undefined, cfg))) {
      return NextResponse.json(
        { success: false, error: `TTS provider "${cfg.provider}" is not configured or unreachable — check /settings` },
        { status: 503 }
      );
    }

    // Build scene texts with word counts for proportional splitting
    const sceneTexts: { scene: typeof targets[0]; text: string; words: number }[] = targets.map((s) => {
      const text = ((lang === 'hi' ? s.narrationHi : s.narration) || '').trim();
      return { scene: s, text, words: countWords(text) };
    });
    const totalWords = sceneTexts.reduce((sum, s) => sum + s.words, 0);
    if (totalWords === 0) {
      return NextResponse.json({ success: false, error: 'No narration text to speak' }, { status: 400 });
    }

    // Join all narrations with paragraph breaks (natural pause in TTS)
    const joinedText = sceneTexts.map((s) => s.text).join('\n\n');
    const charCount = joinedText.length;
    const maxChars = TTS_MAX_CHARS[cfg.provider] || 10000;

    // If text fits in one request, send it directly.
    // If too long, split into ≤maxChars chunks and synthesize each.
    let result: { audio: Buffer; format: 'wav' | 'mp3'; duration: number };

    if (charCount <= maxChars) {
      // Single request — most common case
      result = await synthesize(joinedText, { voice, lang, config: cfg });
    } else {
      // Auto-chunk: split text, synthesize each chunk, merge audio with ffmpeg
      const chunks = chunkText(joinedText, maxChars);
      await mkdir(workDir, { recursive: true });
      const partPaths: string[] = [];
      let format: 'wav' | 'mp3' = 'mp3';
      let totalDuration = 0;

      for (let ci = 0; ci < chunks.length; ci++) {
        const part = await synthesize(chunks[ci], { voice, lang, config: cfg });
        format = part.format;
        totalDuration += part.duration;
        const p = join(workDir, `part-${ci}.${part.format}`);
        await writeFile(p, part.audio);
        partPaths.push(p);
      }

      // Merge audio chunks with ffmpeg concat
      const mergedPath = join(workDir, `merged.${format}`);
      const listPath = join(workDir, 'list.txt');
      await writeFile(listPath, partPaths.map((p) => `file '${p.replace(/'/g, "'\\''")}'`).join('\n'));
      await ffmpegConcat(listPath, mergedPath, format);
      const mergedBuf = await readFile(mergedPath);

      result = { audio: mergedBuf, format, duration: totalDuration };
    }

    // Create temp dir for ffmpeg splitting
    await mkdir(workDir, { recursive: true });
    const ext = result.format === 'wav' ? 'wav' : 'mp3';
    const fullPath = join(workDir, `full.${ext}`);
    await writeFile(fullPath, result.audio);

    // Get actual total duration via ffprobe (more accurate than estimate)
    const totalDuration = await ffprobeDuration(fullPath) || result.duration;
    if (totalDuration <= 0) {
      return NextResponse.json({ success: false, error: 'Could not determine audio duration' }, { status: 500 });
    }

    // Calculate per-scene split points proportional to word count
    const splits: { start: number; duration: number; idx: number }[] = [];
    let cursor = 0;
    for (let i = 0; i < sceneTexts.length; i++) {
      const fraction = sceneTexts[i].words / totalWords;
      const dur = i === sceneTexts.length - 1
        ? totalDuration - cursor  // Last scene gets the remainder
        : Math.round(fraction * totalDuration * 100) / 100;
      splits.push({ start: cursor, duration: dur, idx: i });
      cursor += dur;
    }

    // Split with ffmpeg and upload each segment
    const mime = ext === 'wav' ? 'audio/wav' : 'audio/mpeg';
    let generated = 0;

    for (const split of splits) {
      const { scene } = sceneTexts[split.idx];
      const segPath = join(workDir, `seg-${split.idx}.${ext}`);

      await ffmpegSplit(fullPath, segPath, split.start, split.duration);

      let segBuf: Buffer;
      try {
        segBuf = await readFile(segPath);
      } catch {
        console.warn(`[chapter-tts] segment ${split.idx} split failed, skipping`);
        continue;
      }

      const segDuration = await ffprobeDuration(segPath) || split.duration;

      const stored = await uploadFile(
        segBuf,
        `chapters/${chapterId}/audio/${scene._id}-tts-${Date.now()}.${ext}`,
        `narration-${scene._id}.${ext}`,
        mime
      );

      // Clean up previous audio
      if (scene.audio?.objectKey) await deleteFile(scene.audio.objectKey).catch(() => {});

      scene.audio = {
        url: stored.url,
        objectKey: stored.objectKey,
        duration: segDuration,
        format: ext,
        fileSize: stored.fileSize,
      } as any;
      if (segDuration > 0) scene.duration = Math.ceil((segDuration + 0.3) * 2) / 2;
      await scene.save();
      generated++;
    }

    return NextResponse.json({
      success: true,
      data: {
        generated,
        total: speakable.length,
        provider: cfg.provider,
        totalDuration: Math.round(totalDuration * 10) / 10,
        charCount,
        credits: cfg.provider === 'playht' ? estimatePlayHTCredits(joinedText) : undefined,
      },
    });
  } catch (error: any) {
    console.error('Chapter batch TTS error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  } finally {
    // Cleanup temp dir
    const { rm } = await import('fs/promises');
    rm(workDir, { recursive: true, force: true }).catch(() => {});
  }
}

/* ---- ffmpeg helpers ---- */

function ffprobeDuration(filePath: string): Promise<number> {
  return new Promise((resolve) => {
    const proc = spawn('ffprobe', [
      '-i', filePath, '-show_entries', 'format=duration',
      '-v', 'quiet', '-of', 'csv=p=0',
    ]);
    let out = '';
    proc.stdout?.on('data', (d: Buffer) => { out += d.toString(); });
    proc.on('close', () => resolve(parseFloat(out.trim()) || 0));
    proc.on('error', () => resolve(0));
  });
}

function ffmpegSplit(input: string, output: string, start: number, duration: number): Promise<void> {
  return new Promise((resolve, reject) => {
    const proc = spawn('ffmpeg', [
      '-y', '-ss', String(start), '-t', String(duration),
      '-i', input, '-c', 'copy', output,
    ]);
    proc.on('close', (code) => code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}`)));
    proc.on('error', reject);
  });
}

function ffmpegConcat(listPath: string, outputPath: string, format: 'wav' | 'mp3'): Promise<void> {
  return new Promise((resolve, reject) => {
    const args = [
      '-y', '-f', 'concat', '-safe', '0', '-i', listPath,
      ...(format === 'wav' ? ['-acodec', 'pcm_s16le'] : ['-c', 'copy']),
      outputPath,
    ];
    const proc = spawn('ffmpeg', args);
    proc.on('close', (code) => code === 0 ? resolve() : reject(new Error(`ffmpeg concat exit ${code}`)));
    proc.on('error', reject);
  });
}
