import mongoose, { Schema, Document, Model } from 'mongoose';

const PanelSchema = new Schema(
  {
    id: { type: String, required: true },
    x: { type: Number, required: true },
    y: { type: Number, required: true },
    width: { type: Number, required: true },
    height: { type: Number, required: true },
    imageUrl: { type: String },
  },
  { _id: false }
);

export interface IPageDoc extends Document {
  chapterId: string;
  pageId: string;
  order: number;
  originalUrl: string;
  editedUrl?: string;
  publicId?: string;
  /** MinIO key for the preprocessed (cleaned) image. */
  processedKey?: string;
  /** English narration text extracted by OCR. */
  extractedText?: string;
  /** AI-written cinematic story for this page (whole-chapter generation). */
  aiStory?: string;
  /** Hindi narration text (Devanagari). */
  extractedTextHi?: string;
  /** Raw OCR lines (reading order). */
  ocrRaw?: string;
  ocrProvider?: string;
  panels: any[];
  status: 'active' | 'deleted' | 'split';
  createdAt: Date;
  updatedAt: Date;
}

const PageSchema = new Schema<IPageDoc>(
  {
    chapterId: { type: String, required: true, index: true },
    pageId: { type: String, default: '', index: true },
    order: { type: Number, required: true },
    originalUrl: { type: String, required: true },
    editedUrl: { type: String },
    publicId: { type: String, default: '' },
    processedKey: { type: String, default: '' },
    extractedText: { type: String, default: '' },
    aiStory: { type: String, default: '' },
    extractedTextHi: { type: String, default: '' },
    ocrRaw: { type: String, default: '' },
    ocrProvider: { type: String, default: '' },
    panels: [PanelSchema],
    status: { type: String, enum: ['active', 'deleted', 'split'], default: 'active' },
  },
  { timestamps: true }
);

// A model cached by hot reload with an older schema would silently drop the newer fields
if (
  mongoose.models.Page &&
  !(mongoose.models.Page.schema.path('processedKey') && mongoose.models.Page.schema.path('aiStory'))
) {
  mongoose.deleteModel('Page');
}

export const Page: Model<IPageDoc> = mongoose.models.Page || mongoose.model<IPageDoc>('Page', PageSchema);
