import { NextRequest, NextResponse } from 'next/server';
import { connectDB } from '@/lib/mongodb';
import { Setting } from '@/models/Setting';
import { uploadFile, deleteFile, fileUrl } from '@/lib/minio';
import { BGM_PRESETS, ensurePresetFile } from '@/lib/bgm';
import { extname } from 'path';

export const dynamic = 'force-dynamic';

/** GET — the global background music track (shared by every series/chapter) + preset list. */
export async function GET() {
  try {
    await connectDB();
    const doc = await Setting.findOne({ name: 'bgm' }).lean() as any;
    return NextResponse.json({
      success: true,
      data: {
        bgm: doc?.value?.objectKey ? { ...doc.value, url: fileUrl(doc.value.objectKey) } : null,
        presets: BGM_PRESETS.map(({ id, label, hint }) => ({ id, label, hint })),
      },
    });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/**
 * POST — upload/replace the global bgm (multipart { music: File }).
 * One track for ALL series and chapters — previews, exports and renders mix it under narration.
 */
export async function POST(req: NextRequest) {
  try {
    const formData = await req.formData();
    const file = formData.get('music') as File | null;
    if (!file) return NextResponse.json({ success: false, error: 'music file required' }, { status: 400 });

    await connectDB();
    const prev = await Setting.findOne({ name: 'bgm' }).lean() as any;

    const buf = Buffer.from(await file.arrayBuffer());
    const ext = extname(file.name).replace('.', '') || 'mp3';
    const stored = await uploadFile(buf, `settings/bgm-${Date.now()}.${ext}`, file.name || `bgm.${ext}`, file.type || 'audio/mpeg');

    const value = {
      objectKey: stored.objectKey,
      fileName: file.name || 'bgm',
      fileSize: stored.fileSize,
      format: ext,
      volume: prev?.value?.volume ?? 0.15,
    };
    await Setting.findOneAndUpdate({ name: 'bgm' }, { $set: { value } }, { upsert: true });
    if (prev?.value?.objectKey && prev.value.objectKey !== stored.objectKey) {
      await deleteFile(prev.value.objectKey).catch(() => {});
    }

    return NextResponse.json({ success: true, data: { bgm: { ...value, url: fileUrl(stored.objectKey) } } });
  } catch (error: any) {
    console.error('BGM upload error:', error);
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** PUT — set volume (0-1) and/or select a built-in preset as the active track. */
export async function PUT(req: NextRequest) {
  try {
    const { volume, presetId } = await req.json();
    await connectDB();
    let doc = await Setting.findOne({ name: 'bgm' });
    const prev = (doc?.value || {}) as any;

    if (presetId) {
      const preset = BGM_PRESETS.find((p) => p.id === presetId);
      if (!preset) return NextResponse.json({ success: false, error: `Unknown preset '${presetId}'` }, { status: 400 });
      const { objectKey } = await ensurePresetFile(presetId);
      const value = {
        objectKey,
        fileName: preset.label,
        format: 'wav',
        presetId,
        volume: typeof volume === 'number' ? Math.min(1, Math.max(0, volume)) : (prev.volume ?? 0.15),
      };
      doc = await Setting.findOneAndUpdate({ name: 'bgm' }, { $set: { value } }, { upsert: true, new: true });
      // Custom uploads get deleted when replaced; preset cache keys are shared — keep them.
      if (prev.objectKey && !prev.objectKey.startsWith('settings/bgm-preset-') && prev.objectKey !== objectKey) {
        await deleteFile(prev.objectKey).catch(() => {});
      }
      return NextResponse.json({ success: true, data: { bgm: { ...value, url: fileUrl(objectKey) } } });
    }

    if (!prev.objectKey) return NextResponse.json({ success: false, error: 'No music set' }, { status: 404 });
    doc!.value = { ...prev, volume: Math.min(1, Math.max(0, volume ?? 0.15)) };
    doc!.markModified('value');
    await doc!.save();
    return NextResponse.json({ success: true, data: { bgm: { ...doc!.value, url: fileUrl(prev.objectKey) } } });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}

/** DELETE — remove the global bgm. */
export async function DELETE() {
  try {
    await connectDB();
    const doc = await Setting.findOne({ name: 'bgm' }).lean() as any;
    if (doc?.value?.objectKey) await deleteFile(doc.value.objectKey).catch(() => {});
    await Setting.deleteOne({ name: 'bgm' });
    return NextResponse.json({ success: true });
  } catch (error: any) {
    return NextResponse.json({ success: false, error: error.message }, { status: 500 });
  }
}
