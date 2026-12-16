import mongoose, { Schema, Document, Model } from 'mongoose';

const StoredFileSchema = new Schema(
  {
    url: { type: String, required: true },
    objectKey: { type: String, required: true },
    fileName: { type: String, required: true },
    fileSize: { type: Number, required: true },
    format: { type: String, required: true },
    mimeType: { type: String },
    dimensions: {
      width: Number,
      height: Number,
    },
    duration: Number,
  },
  { _id: false }
);

export interface IChapterDoc extends Document {
  seriesId: mongoose.Types.ObjectId;
  chapterNumber: number;
  title: string;
  /** Short Hindi recap of this chapter's story - fed to later chapters. */
  recap?: string;
  originalCbz?: any;
  editedCbz?: any;
  pages: mongoose.Types.ObjectId[];
  scenes: mongoose.Types.ObjectId[];
  videoProject?: mongoose.Types.ObjectId;
  editorState?: any;
  status: 'uploaded' | 'processing' | 'ready' | 'error';
  /** Server-side FFmpeg render */
  renderVideo?: any;
  renderStatus?: 'idle' | 'rendering' | 'done' | 'error';
  renderProgress?: number;
  renderError?: string;
  /** In-place audio cleanup job */
  audioCleanStatus?: 'idle' | 'cleaning' | 'done' | 'error';
  audioCleanProgress?: number;
  audioCleanError?: string;
  /** One enhanced narration track for the whole chapter (built from all scenes) */
  masterAudio?: any;
  createdAt: Date;
  updatedAt: Date;
}

const ChapterSchema = new Schema<IChapterDoc>(
  {
    seriesId: { type: Schema.Types.ObjectId, ref: 'Series', required: true, index: true },
    chapterNumber: { type: Number, required: true },
    title: { type: String, required: true },
    recap: { type: String, default: '' },
    originalCbz: StoredFileSchema,
    editedCbz: StoredFileSchema,
    pages: [{ type: Schema.Types.ObjectId, ref: 'Page' }],
    scenes: [{ type: Schema.Types.ObjectId, ref: 'Scene' }],
    videoProject: { type: Schema.Types.ObjectId, ref: 'VideoProject' },
    editorState: { type: Schema.Types.Mixed, default: {} },
    status: { type: String, enum: ['uploaded', 'processing', 'ready', 'error'], default: 'uploaded' },
    renderVideo: StoredFileSchema,
    renderStatus: { type: String, enum: ['idle', 'rendering', 'done', 'error'], default: 'idle' },
    renderProgress: { type: Number, default: 0 },
    renderError: { type: String, default: '' },
    audioCleanStatus: { type: String, enum: ['idle', 'cleaning', 'done', 'error'], default: 'idle' },
    audioCleanProgress: { type: Number, default: 0 },
    audioCleanError: { type: String, default: '' },
    masterAudio: StoredFileSchema,
  },
  { timestamps: true }
);

// A model cached by hot reload with an older schema would silently drop the newer fields
if (mongoose.models.Chapter && (!mongoose.models.Chapter.schema.path('originalCbz.objectKey') || !mongoose.models.Chapter.schema.path('recap') || !mongoose.models.Chapter.schema.path('renderStatus') || !mongoose.models.Chapter.schema.path('audioCleanStatus') || !mongoose.models.Chapter.schema.path('masterAudio'))) mongoose.deleteModel('Chapter');

export const Chapter: Model<IChapterDoc> = mongoose.models.Chapter || mongoose.model<IChapterDoc>('Chapter', ChapterSchema);
