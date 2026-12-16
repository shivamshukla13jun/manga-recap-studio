'use client';

import React, { useEffect, useRef, useState, use } from 'react';
import Navbar from '@/components/Navbar';
import Link from 'next/link';
import { BookOpen, Film, Library, RefreshCw, Loader2, Upload, FileArchive, Trash2, AlertTriangle, Check, X, Sparkles, CheckSquare, Square, ImagePlus } from 'lucide-react';
import { formatBytes } from '@/lib/uploadWithProgress';
import { extractCbzInBrowser, ClientPage } from '@/lib/cbzClient';
import { extractPdfInBrowser } from '@/lib/pdfClient';
import { buildChapterPdfBlob } from '@/lib/pdfBuildClient';

export const dynamic = 'force-dynamic';

export default function SeriesDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolvedParams = use(params);
  const seriesId = resolvedParams.id;

  const [series, setSeries] = useState<any>(null);
  const [chapters, setChapters] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [inLibrary, setInLibrary] = useState(false);
  const coverInputRef = useRef<HTMLInputElement>(null);
  const [coverUploading, setCoverUploading] = useState(false);

  const handleCoverUpdate = async (file?: File | null) => {
    if (!file || coverUploading) return;
    setCoverUploading(true);
    try {
      const fd = new FormData();
      fd.append('cover', file);
      const res = await fetch(`/api/series/${seriesId}/cover`, { method: 'POST', body: fd });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Cover update failed');
      setSeries((prev: any) => (prev ? { ...prev, ...data.data } : prev));
    } catch (e: any) {
      alert(e.message || 'Cover update failed');
    } finally {
      setCoverUploading(false);
      if (coverInputRef.current) coverInputRef.current.value = '';
    }
  };

  // Chapter file upload state (.cbz or .pdf)
  const fileRef = useRef<HTMLInputElement>(null);
  const [chapterFile, setChapterFile] = useState<File | null>(null);
  const [chapterNumber, setChapterNumber] = useState('');
  const [chapterTitle, setChapterTitle] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadProgressLabel, setUploadProgressLabel] = useState('');
  // Page-selection review — extracted pages with preview URLs; `keep=false`
  // means the page is never uploaded or added to the chapter. Kept pages are
  // renumbered 1..N in the array's visual order (reorderable), and the
  // stored chapter PDF is built from kept pages in the same order — so
  // PDF page ↔ order stays aligned for whole-chapter AI story generation.
  const [reviewPages, setReviewPages] = useState<
    (ClientPage & { text?: string; url: string; keep: boolean })[] | null
  >(null);

  // Multi-chapter story generation queue
  const [selectedChapters, setSelectedChapters] = useState<Set<string>>(new Set());
  const [generating, setGenerating] = useState(false);
  const [genProgress, setGenProgress] = useState<{ idx: number; total: number; chapterTitle: string; status: string } | null>(null);
  const [genResults, setGenResults] = useState<{ chapterId: string; ok: boolean; msg: string }[]>([]);

  // Delete state
  const [deletingChapterId, setDeletingChapterId] = useState<string | null>(null);
  const [confirmDeleteChapter, setConfirmDeleteChapter] = useState<string | null>(null);
  const [deletingSeries, setDeletingSeries] = useState(false);
  const [confirmDeleteSeries, setConfirmDeleteSeries] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  const loadDetails = async () => {
    try {
      const [seriesRes, chaptersRes, libRes] = await Promise.all([
        fetch(`/api/series/${seriesId}`),
        fetch(`/api/chapters?seriesId=${seriesId}`),
        fetch('/api/library'),
      ]);
      const sData = await seriesRes.json();
      const cData = await chaptersRes.json();
      const lData = await libRes.json();

      if (sData.success) setSeries(sData.data);
      if (cData.success) setChapters(cData.data);
      if (lData.success) {
        const found = lData.data.find((item: any) => item.seriesId?._id === seriesId || item.seriesId === seriesId);
        setInLibrary(Boolean(found));
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    const t = setTimeout(loadDetails, 0);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesId]);

  // Poll while any chapter is still processing
  useEffect(() => {
    const hasProcessing = chapters.some((c) => c.status === 'processing');
    if (!hasProcessing) return;
    const interval = setInterval(async () => {
      try {
        const res = await fetch(`/api/chapters?seriesId=${seriesId}`);
        const data = await res.json();
        if (data.success) setChapters(data.data);
      } catch { /* ignore */ }
    }, 3000);
    return () => clearInterval(interval);
  }, [chapters, seriesId]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadDetails();
  };

  const toggleLibrary = async () => {
    try {
      if (inLibrary) {
        await fetch(`/api/library?seriesId=${seriesId}`, { method: 'DELETE' });
        setInLibrary(false);
      } else {
        await fetch('/api/library', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ seriesId, isFavorite: true }),
        });
        setInLibrary(true);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chapterFile) return setUploadError('Choose a .cbz or .pdf file first');
    if (!chapterNumber.trim()) return setUploadError('Chapter number is required');
    setUploading(true);
    setUploadError('');
    setUploadProgress(0);
    const isPdf = /\.pdf$/i.test(chapterFile.name);
    setUploadProgressLabel(isPdf ? 'Rendering PDF pages…' : 'Extracting pages from CBZ…');
    try {
      // 1. Extract page images in the browser (PDF pages render to PNG and
      //    carry their embedded text, so they can skip OCR entirely)
      const pages: (ClientPage & { text?: string })[] = isPdf
        ? await extractPdfInBrowser(chapterFile, (done, total) =>
            setUploadProgressLabel(`Rendering PDF page ${done}/${total}…`))
        : await extractCbzInBrowser(chapterFile);
      if (pages.length === 0) throw new Error(isPdf ? 'The PDF has no pages' : 'No image pages found in the CBZ file');

      // 2. Hand off to the review step — the user unchecks pages to skip
      //    (covers, credits…) before anything is stored server-side.
      setReviewPages(
        pages.map((p) => ({ ...p, url: URL.createObjectURL(p.blob), keep: true }))
      );
    } catch (err: any) {
      setUploadError(err.message || 'Upload failed');
    } finally {
      setUploading(false);
      setUploadProgress(0);
      setUploadProgressLabel('');
    }
  };

  const cancelReview = () => {
    reviewPages?.forEach((p) => URL.revokeObjectURL(p.url));
    setReviewPages(null);
  };

  // Phase 2 — runs after the user confirms the page selection.
  const confirmUpload = async () => {
    if (!reviewPages || !chapterFile) return;
    const selected = reviewPages.filter((p) => p.keep);
    if (!selected.length) return setUploadError('Select at least one page to upload');
    reviewPages.forEach((p) => URL.revokeObjectURL(p.url));
    setReviewPages(null);

    setUploading(true);
    setUploadError('');
    setUploadProgress(0);
    try {
      // 1. Create the chapter doc (JSON, fast)
      setUploadProgressLabel('Creating chapter…');
      const createRes = await fetch('/api/chapters', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          seriesId,
          chapterNumber: parseFloat(chapterNumber),
          title: chapterTitle.trim() || `Chapter ${chapterNumber}`,
        }),
      });
      const createData = await createRes.json();
      if (!createData.success) throw new Error(createData.error || 'Failed to create chapter');
      const chapterId = createData.data._id;

      // 2. Build the chapter PDF in the BROWSER from the kept pages only —
      //    nothing is generated server-side. Skipped pages are excluded, and
      //    CBZ chapters get a real PDF too. Gemini's whole-chapter story
      //    generation reads this document visually.
      setUploadProgressLabel('Building chapter PDF…');
      const docPdf = await buildChapterPdfBlob(selected, (done, total) =>
        setUploadProgressLabel(`Building chapter PDF — page ${done}/${total}…`));
      setUploadProgressLabel('Storing chapter PDF for AI story generation…');
      const docFd = new FormData();
      docFd.append('document', docPdf, `${chapterFile.name.replace(/\.[^.]+$/, '')}.pdf`);
      const docRes = await fetch(`/api/chapters/${chapterId}/document`, { method: 'POST', body: docFd });
      const docData = await docRes.json().catch(() => ({}));
      if (!docData.success) {
        console.warn('Chapter PDF storage failed:', docData.error || docRes.status);
        setUploadProgressLabel(`PDF storage failed (${docData.error || docRes.status}) — continuing without it; Gemini whole-chapter stories need the PDF, re-upload it in the studio`);
      }

      // 3. Upload each kept page one-by-one, renumbered 1..N in the user's
      //    chosen order — the built PDF contains only kept pages in this same
      //    order, so PDF page ↔ order stays aligned for AI stories.
      let uploaded = 0;
      let skipped = 0;
      for (let i = 0; i < selected.length; i++) {
        const page = selected[i];
        const order = i + 1;
        const pct = Math.round(((i + 1) / selected.length) * 100);
        setUploadProgress(pct);
        setUploadProgressLabel(`Uploading page ${order}/${selected.length} — ${page.fileName} (${formatBytes(page.size)})`);

        const fd = new FormData();
        fd.append('page', page.blob, page.fileName);
        fd.append('order', String(order));
        if (page.text) fd.append('extractedText', page.text);
        const res = await fetch(`/api/chapters/${chapterId}/pages`, { method: 'POST', body: fd });
        const data = await res.json();
        if (res.status === 409) {
          skipped++; // duplicate order — already exists, skip
          continue;
        }
        if (!data.success) throw new Error(`Page ${order}: ${data.error || 'upload failed'}`);
        uploaded++;
      }
      if (skipped > 0) {
        setUploadProgressLabel(`Uploaded ${uploaded} pages, skipped ${skipped} duplicates`);
      }

      // 4. Finalize — mark chapter ready
      setUploadProgressLabel('Finalizing…');
      const finRes = await fetch(`/api/chapters/${chapterId}/finalize`, { method: 'POST' });
      const finData = await finRes.json();
      if (!finData.success) throw new Error(finData.error || 'Finalize failed');

      setUploadProgress(100);
      setUploadProgressLabel(`Done — ${uploaded} pages uploaded`);
      setChapterFile(null);
      setChapterNumber('');
      setChapterTitle('');
      if (fileRef.current) fileRef.current.value = '';
      await loadDetails();
    } catch (err: any) {
      setUploadError(err.message || 'Upload failed');
    } finally {
      setUploading(false);
      setUploadProgress(0);
      setUploadProgressLabel('');
    }
  };

  const handleDeleteChapter = async (chapterId: string) => {
    setDeletingChapterId(chapterId);
    setDeleteError('');
    try {
      const res = await fetch(`/api/chapters/${chapterId}`, { method: 'DELETE' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Delete failed');
      setConfirmDeleteChapter(null);
      setChapters((prev) => prev.filter((c) => c._id !== chapterId));
    } catch (err: any) {
      setDeleteError(err.message || 'Failed to delete chapter');
    } finally {
      setDeletingChapterId(null);
    }
  };

  const handleDeleteSeries = async () => {
    setDeletingSeries(true);
    setDeleteError('');
    try {
      const res = await fetch(`/api/series/${seriesId}`, { method: 'DELETE' });
      const data = await res.json();
      if (!data.success) throw new Error(data.error || 'Delete failed');
      // Navigate away — series no longer exists
      window.location.href = '/';
    } catch (err: any) {
      setDeleteError(err.message || 'Failed to delete series');
      setDeletingSeries(false);
    }
  };

  const toggleChapter = (id: string) => {
    setSelectedChapters((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };
  const selectAllChapters = () => setSelectedChapters(new Set(chapters.filter((c) => c.status === 'ready').map((c) => c._id)));
  const selectNoneChapters = () => setSelectedChapters(new Set());

  const handleGenerateStories = async () => {
    if (generating || selectedChapters.size === 0) return;
    setGenerating(true);
    setGenResults([]);
    setGenProgress(null);
    try {
      const res = await fetch(`/api/series/${seriesId}/generate-stories`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapterIds: Array.from(selectedChapters) }),
      });
      if (!res.body) throw new Error('No response stream');
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split('\n');
        buf = lines.pop() || '';
        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const ev = JSON.parse(line);
            if (ev.type === 'start') setGenProgress({ idx: 0, total: ev.total, chapterTitle: '', status: 'Starting…' });
            else if (ev.type === 'chapter_start') setGenProgress((p) => ({ idx: ev.idx, total: p?.total || 1, chapterTitle: ev.title, status: 'Generating…' }));
            else if (ev.type === 'chapter_generating') setGenProgress((p) => ({ ...p!, status: 'AI generating story…' }));
            else if (ev.type === 'chapter_done') {
              setGenResults((r) => [...r, { chapterId: ev.chapterId, ok: true, msg: `${ev.stories} stories via ${ev.provider}` }]);
              setGenProgress((p) => ({ ...p!, status: 'Done' }));
            } else if (ev.type === 'chapter_error') {
              setGenResults((r) => [...r, { chapterId: ev.chapterId, ok: false, msg: ev.error }]);
            } else if (ev.type === 'chapter_skip') {
              setGenResults((r) => [...r, { chapterId: ev.chapterId, ok: false, msg: ev.reason }]);
            }
          } catch { /* skip bad line */ }
        }
      }
    } catch (err: any) {
      setGenResults((r) => [...r, { chapterId: '', ok: false, msg: err.message || 'Request failed' }]);
    } finally {
      setGenerating(false);
      setGenProgress(null);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col">
        <Navbar />
        <div className="flex-1 flex items-center justify-center">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-500" />
        </div>
      </div>
    );
  }

  if (!series) {
    return (
      <div className="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col">
        <Navbar />
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
          <h1 className="text-xl font-bold mb-2">Series Not Found</h1>
          <p className="text-neutral-400 text-sm mb-4">Create a series first, then upload chapter .cbz files.</p>
          <Link href="/" className="text-indigo-400 hover:underline">Return to Explore</Link>
        </div>
      </div>
    );
  }

  const inputCls =
    'bg-neutral-950 border border-neutral-800 rounded-xl px-3 py-2 text-sm text-white placeholder-neutral-500 focus:outline-none focus:border-indigo-500 transition-all';

  return (
    <div className="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col">
      <Navbar />

      {/* Banner & Header */}
      <div className="relative w-full h-[340px] sm:h-[420px] overflow-hidden">
        {series.bannerImage && (
          <img
            src={series.bannerImage}
            alt={series.title}
            referrerPolicy="no-referrer"
            className="w-full h-full object-cover opacity-30 blur-xs scale-105"
          />
        )}
        <div className="absolute inset-0 bg-gradient-to-t from-neutral-950 via-neutral-950/70 to-transparent" />

        <div className="absolute inset-x-0 bottom-0 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-8 flex flex-col sm:flex-row items-start sm:items-end gap-6">
          <div className="relative w-36 sm:w-48 aspect-[3/4] rounded-2xl overflow-hidden shadow-2xl border-4 border-neutral-900 flex-shrink-0 bg-neutral-900 group">
            {series.coverImage ? (
              <img
                src={series.coverImage}
                alt={series.title}
                referrerPolicy="no-referrer"
                className="w-full h-full object-cover"
              />
            ) : (
              <div className="w-full h-full flex items-center justify-center text-neutral-700">
                <BookOpen className="w-10 h-10" />
              </div>
            )}
            <button
              type="button"
              onClick={() => coverInputRef.current?.click()}
              disabled={coverUploading}
              className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 transition-opacity flex flex-col items-center justify-center gap-1.5 text-white text-xs font-semibold"
              title="Change cover image"
            >
              {coverUploading ? <Loader2 className="w-6 h-6 animate-spin" /> : <ImagePlus className="w-6 h-6" />}
              <span>{coverUploading ? 'Uploading…' : 'Change cover'}</span>
            </button>
            <input
              ref={coverInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => handleCoverUpdate(e.target.files?.[0])}
            />
          </div>
          <div className="flex-1">
            <div className="flex flex-wrap items-center gap-2 mb-2">
              <span className="bg-indigo-600 text-white text-[11px] font-bold px-3 py-1 rounded-full uppercase">
                {series.status}
              </span>
              <span className="bg-neutral-800 text-neutral-300 text-xs font-medium px-3 py-1 rounded-full">
                {series.releaseYear}
              </span>
              <span className="bg-neutral-800 text-neutral-300 text-xs font-medium px-3 py-1 rounded-full">
                {series.language}
              </span>
            </div>
            <h1 className="text-2xl sm:text-4xl font-black text-white mb-2">{series.title}</h1>
            {series.author && (
              <p className="text-sm text-neutral-400 mb-2">By <span className="text-neutral-200 font-semibold">{series.author}</span> {series.artist && `• Art by ${series.artist}`}</p>
            )}
            <p className="text-sm text-neutral-300 max-w-3xl line-clamp-3 mb-4">{series.description}</p>
            <div className="flex flex-wrap items-center gap-4">
              <button
                onClick={toggleLibrary}
                className={`flex items-center space-x-2 px-5 py-2.5 rounded-xl text-sm font-semibold transition-all shadow-md ${
                  inLibrary ? 'bg-neutral-800 text-indigo-400 border border-indigo-500/30' : 'bg-indigo-600 text-white hover:bg-indigo-700'
                }`}
              >
                <Library className="w-4 h-4" />
                <span>{inLibrary ? 'In My Library' : 'Save to Library'}</span>
              </button>
              <button
                onClick={handleRefresh}
                disabled={refreshing}
                className="flex items-center space-x-2 bg-neutral-800 hover:bg-neutral-700 text-white px-5 py-2.5 rounded-xl text-sm font-semibold transition-all border border-neutral-700 shadow"
              >
                <RefreshCw className={`w-4 h-4 text-emerald-400 ${refreshing ? 'animate-spin' : ''}`} />
                <span>{refreshing ? 'Refreshing...' : 'Refresh'}</span>
              </button>
              {!confirmDeleteSeries ? (
                <button
                  onClick={() => { setConfirmDeleteSeries(true); setDeleteError(''); }}
                  className="flex items-center space-x-2 bg-red-600/20 hover:bg-red-600/40 text-red-400 px-5 py-2.5 rounded-xl text-sm font-semibold transition-all border border-red-500/30"
                >
                  <Trash2 className="w-4 h-4" />
                  <span>Delete Series</span>
                </button>
              ) : (
                <div className="flex items-center space-x-2">
                  <button
                    onClick={handleDeleteSeries}
                    disabled={deletingSeries}
                    className="flex items-center space-x-2 bg-red-600 hover:bg-red-700 disabled:opacity-50 text-white px-5 py-2.5 rounded-xl text-sm font-semibold transition-all shadow"
                  >
                    {deletingSeries ? <Loader2 className="w-4 h-4 animate-spin" /> : <AlertTriangle className="w-4 h-4" />}
                    <span>{deletingSeries ? 'Deleting...' : 'Confirm Delete'}</span>
                  </button>
                  <button
                    onClick={() => setConfirmDeleteSeries(false)}
                    disabled={deletingSeries}
                    className="text-neutral-400 hover:text-white text-sm px-3 py-2.5 rounded-xl transition-colors"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Chapter Upload */}
      <main className="flex-1 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 w-full space-y-6">
        <form onSubmit={handleUpload} className="bg-neutral-900 border border-neutral-800 rounded-2xl p-5 space-y-4">
          <h2 className="text-sm font-bold text-white flex items-center space-x-2 uppercase tracking-wider">
            <Upload className="w-4 h-4 text-indigo-400" />
            <span>Upload Chapter (.cbz / .pdf)</span>
          </h2>
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              disabled={!!reviewPages}
              className="flex items-center justify-center space-x-2 bg-neutral-800 hover:bg-neutral-700 border border-dashed border-neutral-600 hover:border-indigo-500 text-neutral-300 px-4 py-2.5 rounded-xl text-sm transition-all disabled:opacity-50"
            >
              <FileArchive className="w-4 h-4 text-indigo-400" />
              <span className="truncate max-w-[220px]">{chapterFile ? chapterFile.name : 'Choose .cbz or .pdf'}</span>
            </button>
            <input ref={fileRef} type="file" accept=".cbz,.zip,.pdf" onChange={(e) => setChapterFile(e.target.files?.[0] || null)} className="hidden" />
            <input
              className={`${inputCls} w-28`}
              placeholder="Ch. #"
              type="number"
              step="any"
              value={chapterNumber}
              onChange={(e) => setChapterNumber(e.target.value)}
            />
            <input
              className={`${inputCls} flex-1`}
              placeholder="Chapter title (optional)"
              value={chapterTitle}
              onChange={(e) => setChapterTitle(e.target.value)}
            />
            <button
              type="submit"
              disabled={uploading || !chapterFile || !!reviewPages}
              className="inline-flex items-center justify-center space-x-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-semibold px-5 py-2.5 rounded-xl text-sm transition-all shadow"
            >
              {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
              <span>{uploading ? 'Uploading…' : 'Upload'}</span>
            </button>
          </div>
          {/* Upload progress */}
          {uploading && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs text-neutral-400">
                <span>{uploadProgressLabel || 'Preparing…'}</span>
                <span>{uploadProgress}%</span>
              </div>
              <div className="w-full bg-neutral-800 rounded-full h-2 overflow-hidden">
                <div
                  className="bg-indigo-500 h-full rounded-full transition-all duration-300 ease-out"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          )}
          {uploadError && <p className="text-xs text-red-400">{uploadError}</p>}
          <p className="text-[11px] text-neutral-500">A .cbz is a ZIP archive of the chapter&apos;s page images; a .pdf is rendered page-by-page. Both are processed in your browser — you pick which pages to keep, then they upload one by one to MinIO (PDF embedded text comes along, skipping OCR).</p>
        </form>

        {/* Page-selection review — choose which pages to keep before storing */}
        {reviewPages && (
          <div className="bg-neutral-900 border border-indigo-500/40 rounded-2xl p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h2 className="text-sm font-bold text-white uppercase tracking-wider">
                Select pages to keep — {reviewPages.filter((p) => p.keep).length} of {reviewPages.length}
              </h2>
              <div className="flex items-center space-x-3 text-xs">
                <button
                  type="button"
                  onClick={() => setReviewPages((prev) => prev?.map((p) => ({ ...p, keep: true })) || null)}
                  className="text-indigo-400 hover:text-indigo-300 font-semibold"
                >
                  Select all
                </button>
                <button
                  type="button"
                  onClick={() => setReviewPages((prev) => prev?.map((p) => ({ ...p, keep: false })) || null)}
                  className="text-neutral-400 hover:text-neutral-300 font-semibold"
                >
                  Select none
                </button>
              </div>
            </div>
            <p className="text-[11px] text-neutral-500">
              ✕ removes a page entirely (covers, credits, ads — never uploaded). ‹ › reorders. Click a removed page to restore it.
            </p>
            <div className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-10 gap-1.5 max-h-[55vh] overflow-y-auto pr-1">
              {reviewPages.map((p, i) => (
                <div
                  key={p.order}
                  className={`relative rounded-lg overflow-hidden border-2 transition-all group ${
                    p.keep
                      ? 'border-indigo-500/60 hover:border-indigo-400'
                      : 'border-neutral-700 opacity-40 hover:opacity-70'
                  }`}
                  title={`${p.fileName}${p.text ? ' • has text' : ''}`}
                >
                  <img
                    src={p.url}
                    alt={`Page ${p.order}`}
                    onClick={() =>
                      !p.keep &&
                      setReviewPages(
                        (prev) => prev?.map((pg, j) => (j === i ? { ...pg, keep: true } : pg)) || null
                      )
                    }
                    className={`w-full h-24 object-cover object-top bg-neutral-800 ${p.keep ? '' : 'cursor-pointer'}`}
                  />
                  {/* top controls: reorder + remove (only on kept pages) */}
                  {p.keep && (
                    <div className="absolute top-0 inset-x-0 flex items-center justify-between px-0.5 pt-0.5 bg-gradient-to-b from-black/70 to-transparent">
                      <div className="flex space-x-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                        <button
                          type="button"
                          disabled={i === 0}
                          onClick={() =>
                            setReviewPages((prev) => {
                              if (!prev || i === 0) return prev;
                              const arr = [...prev];
                              [arr[i - 1], arr[i]] = [arr[i], arr[i - 1]];
                              return arr;
                            })
                          }
                          className="w-4 h-4 rounded bg-neutral-900/80 text-white text-[10px] leading-none flex items-center justify-center hover:bg-indigo-600 disabled:opacity-30"
                          title="Move earlier"
                        >
                          ‹
                        </button>
                        <button
                          type="button"
                          disabled={i === reviewPages.length - 1}
                          onClick={() =>
                            setReviewPages((prev) => {
                              if (!prev || i === prev.length - 1) return prev;
                              const arr = [...prev];
                              [arr[i + 1], arr[i]] = [arr[i], arr[i + 1]];
                              return arr;
                            })
                          }
                          className="w-4 h-4 rounded bg-neutral-900/80 text-white text-[10px] leading-none flex items-center justify-center hover:bg-indigo-600 disabled:opacity-30"
                          title="Move later"
                        >
                          ›
                        </button>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          setReviewPages(
                            (prev) => prev?.map((pg, j) => (j === i ? { ...pg, keep: false } : pg)) || null
                          )
                        }
                        className="w-4 h-4 rounded bg-red-600/90 text-white flex items-center justify-center hover:bg-red-500"
                        title="Remove page"
                      >
                        <X className="w-2.5 h-2.5" />
                      </button>
                    </div>
                  )}
                  <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-1 pb-0.5 pt-3 flex items-center justify-between pointer-events-none">
                    <span className="text-[10px] font-bold text-white truncate">Pg {p.order}</span>
                    {p.keep && (
                      <span className="w-3.5 h-3.5 rounded-full bg-indigo-500 flex items-center justify-center flex-shrink-0">
                        <Check className="w-2 h-2 text-white" />
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <div className="flex items-center justify-end space-x-2">
              <button
                type="button"
                onClick={cancelReview}
                className="px-4 py-2 rounded-xl text-sm font-semibold text-neutral-300 bg-neutral-800 hover:bg-neutral-700 transition-all"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmUpload}
                disabled={!reviewPages.some((p) => p.keep)}
                className="inline-flex items-center space-x-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-semibold px-5 py-2 rounded-xl text-sm transition-all shadow"
              >
                <Upload className="w-4 h-4" />
                <span>Upload {reviewPages.filter((p) => p.keep).length} pages</span>
              </button>
            </div>
          </div>
        )}

        {deleteError && (
          <div className="bg-red-600/20 border border-red-500/30 rounded-xl px-4 py-3 flex items-center space-x-2 text-red-400 text-sm">
            <AlertTriangle className="w-4 h-4 flex-shrink-0" />
            <span>{deleteError}</span>
            <button onClick={() => setDeleteError('')} className="ml-auto text-red-400 hover:text-white text-xs">Dismiss</button>
          </div>
        )}

        {/* Chapters Section */}
        <div className="flex items-center justify-between flex-wrap gap-3">
          <h2 className="text-xl font-bold text-white flex items-center space-x-2">
            <BookOpen className="w-5 h-5 text-indigo-400" />
            <span>Chapters ({chapters.length})</span>
          </h2>
          {chapters.length > 0 && (
            <div className="flex items-center gap-2 flex-wrap">
              <button onClick={selectAllChapters} className="text-indigo-400 hover:text-indigo-300 text-xs font-semibold">Select all</button>
              <button onClick={selectNoneChapters} className="text-neutral-400 hover:text-neutral-300 text-xs font-semibold">Select none</button>
              <button
                onClick={handleGenerateStories}
                disabled={generating || selectedChapters.size === 0}
                className="inline-flex items-center space-x-1.5 bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white px-4 py-2 rounded-xl text-xs font-bold transition-all shadow"
                title="Generate AI stories for selected chapters one by one (sequential queue)"
              >
                {generating ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                <span>{generating ? 'Generating…' : `Generate Stories (${selectedChapters.size})`}</span>
              </button>
            </div>
          )}
        </div>

        {/* Generation progress */}
        {genProgress && (
          <div className="bg-purple-600/10 border border-purple-500/30 rounded-xl px-4 py-3 space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-purple-300 font-semibold">
                Chapter {genProgress.idx + 1}/{genProgress.total}: {genProgress.chapterTitle}
              </span>
              <span className="text-purple-400">{genProgress.status}</span>
            </div>
            <div className="w-full bg-neutral-800 rounded-full h-1.5 overflow-hidden">
              <div
                className="bg-purple-500 h-full rounded-full transition-all duration-500"
                style={{ width: `${Math.round(((genProgress.idx + (genProgress.status === 'Done' ? 1 : 0.5)) / genProgress.total) * 100)}%` }}
              />
            </div>
          </div>
        )}
        {genResults.length > 0 && !generating && (
          <div className="bg-neutral-900 border border-neutral-800 rounded-xl px-4 py-3 space-y-1">
            <p className="text-xs font-bold text-white mb-1">Generation results</p>
            {genResults.map((r, i) => (
              <p key={i} className={`text-xs ${r.ok ? 'text-emerald-400' : 'text-red-400'}`}>
                {r.ok ? <Check className="w-3 h-3 inline mr-1" /> : <X className="w-3 h-3 inline mr-1" />}
                {r.msg}
              </p>
            ))}
          </div>
        )}

        {chapters.length === 0 ? (
          <div className="text-center py-16 bg-neutral-900/50 rounded-2xl border border-neutral-800">
            <FileArchive className="w-10 h-10 text-neutral-600 mx-auto mb-3" />
            <p className="text-sm text-neutral-400">No chapters yet — upload a .cbz or .pdf above to create the first one.</p>
          </div>
        ) : (
          <div className="space-y-3">
            {chapters.map((chap) => (
              <div
                key={chap._id}
                className="bg-neutral-900 border border-neutral-800 rounded-2xl p-4 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow hover:border-neutral-700 transition-all"
              >
                <div className="flex items-center space-x-4">
                  {/* Selection checkbox */}
                  <button
                    type="button"
                    onClick={() => toggleChapter(chap._id)}
                    disabled={chap.status !== 'ready'}
                    className="flex-shrink-0 text-neutral-400 hover:text-indigo-400 disabled:opacity-30 transition-colors"
                    title={chap.status === 'ready' ? 'Select for story generation' : 'Chapter not ready'}
                  >
                    {selectedChapters.has(chap._id) ? <CheckSquare className="w-5 h-5 text-indigo-400" /> : <Square className="w-5 h-5" />}
                  </button>
                  <div className="w-12 h-12 rounded-xl bg-indigo-600/20 text-indigo-400 font-bold flex items-center justify-center text-lg flex-shrink-0">
                    {chap.chapterNumber}
                  </div>
                  <div>
                    <h3 className="font-bold text-white text-base">{chap.title}</h3>
                    <p className="text-xs text-neutral-400">
                      Chapter #{chap.chapterNumber} • {chap.pages?.length || 0} pages •{' '}
                      {chap.status === 'processing' ? (
                        <span className="text-amber-400 inline-flex items-center space-x-1">
                          <Loader2 className="w-3 h-3 animate-spin inline" />
                          <span>Extracting pages…</span>
                        </span>
                      ) : chap.status === 'error' ? (
                        <span className="text-red-400">Error — try re-uploading</span>
                      ) : (
                        <span>{chap.status}</span>
                      )}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3 w-full sm:w-auto justify-end">
                  {chap.status === 'processing' ? (
                    <span className="inline-flex items-center space-x-2 text-amber-400 text-xs font-semibold px-4 py-2">
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Processing…</span>
                    </span>
                  ) : (
                    <>
                      <Link
                        href={`/chapters/${chap._id}/reader`}
                        className="flex-1 sm:flex-none inline-flex items-center justify-center space-x-1.5 bg-neutral-800 hover:bg-neutral-700 text-white px-4 py-2 rounded-xl text-xs font-semibold transition-all border border-neutral-700"
                      >
                        <BookOpen className="w-3.5 h-3.5 text-indigo-400" />
                        <span>Reader</span>
                      </Link>
                      <Link
                        href={`/chapters/${chap._id}/studio`}
                        className="flex-1 sm:flex-none inline-flex items-center justify-center space-x-1.5 bg-purple-600 hover:bg-purple-700 text-white px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow"
                      >
                        <Film className="w-3.5 h-3.5" />
                        <span>Video Studio</span>
                      </Link>
                    </>
                  )}
                  {confirmDeleteChapter === chap._id ? (
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleDeleteChapter(chap._id)}
                        disabled={deletingChapterId === chap._id}
                        className="inline-flex items-center justify-center space-x-1.5 bg-red-600 hover:bg-red-700 disabled:opacity-50 text-white px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow"
                      >
                        {deletingChapterId === chap._id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                        <span>{deletingChapterId === chap._id ? 'Deleting...' : 'Confirm'}</span>
                      </button>
                      <button
                        onClick={() => setConfirmDeleteChapter(null)}
                        disabled={deletingChapterId === chap._id}
                        className="text-neutral-400 hover:text-white text-xs px-2 py-2 rounded-xl transition-colors"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => { setConfirmDeleteChapter(chap._id); setDeleteError(''); }}
                      className="flex-shrink-0 inline-flex items-center justify-center space-x-1.5 bg-red-600/20 hover:bg-red-600/40 text-red-400 px-4 py-2 rounded-xl text-xs font-semibold transition-all border border-red-500/30"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>Delete</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
