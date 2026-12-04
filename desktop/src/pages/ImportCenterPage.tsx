import React, { useState } from 'react';
import { FolderOpen, Globe, HardDrive, Scissors, Upload, Youtube, Tv, Radio, X } from 'lucide-react';
import { api } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';

export const ImportCenterPage: React.FC = () => {
  const {
    activeProjectId,
    refreshVideos,
    refreshClips,
    setActiveNav,
    setSelectedVideoId,
    setActiveEditingProject,
    importProgress,
    setImportProgress,
    showToast,
  } = useStudioStore();

  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [manualPath, setManualPath] = useState('');
  const [sourceType, setSourceType] = useState<'youtube' | 'twitch' | 'kick' | 'url'>('youtube');
  const [sourceUrl, setSourceUrl] = useState('');
  const [downloadPermitted, setDownloadPermitted] = useState(true);
  const [downloadQuality, setDownloadQuality] = useState<'best' | '1440p' | '1080p' | '720p'>('best');
  const [rangeStart, setRangeStart] = useState('');
  const [rangeEnd, setRangeEnd] = useState('');
  const [activeImportJobId, setActiveImportJobId] = useState<string | null>(null);
  const [importLog, setImportLog] = useState<string[]>([]);

  const log = (msg: string) => setImportLog((prev) => [msg, ...prev].slice(0, 20));

  const handleOpenFiles = async () => {
    if (!window.viralcut?.openVideoFiles) {
      showToast('info', 'Use drag-and-drop or enter a local file path below.');
      return;
    }
    const paths = await window.viralcut.openVideoFiles();
    if (paths.length) await importPaths(paths);
  };

  const handleOpenFolder = async () => {
    if (!window.viralcut?.openVideoFolder) return;
    const paths = await window.viralcut.openVideoFolder();
    if (paths.length) await importPaths(paths);
  };

  const importPaths = async (paths: string[]) => {
    setBusy(true);
    setImportProgress({
      status: 'importing',
      percent: 5,
      stage: `Scanning ${paths.length} item(s)...`,
      detail: paths[0],
      source: 'local',
    });
    try {
      const res = await api.importLocalPaths(paths, activeProjectId || undefined);
      setImportProgress({
        status: 'completed',
        percent: 100,
        stage: `Imported ${res.imported.length} video(s)`,
        detail: res.imported[0]?.filename || '',
        source: 'local',
      });
      await refreshVideos();
      if (res.imported.length) {
        setSelectedVideoId(res.imported[0].id);
        showToast('success', `Imported ${res.imported.length} video(s)`);
        log(`Imported ${res.imported.map((v) => v.filename).join(', ')}`);
      }
      if (res.errors?.length) {
        res.errors.forEach((e: any) => log(`Error (${e.path}): ${e.error}`));
      }
    } catch (err: any) {
      setImportProgress({
        status: 'failed',
        percent: 0,
        stage: 'Import failed',
        detail: err.message,
        source: 'local',
      });
      showToast('error', err.message);
      log(`Import error: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files || []);
    if (!files.length) return;

    // Resolve real local disk path via Electron 33 webUtils bridge (zero-copy for 1-5hr 4K files)
    const directPaths = files
      .map((f: any) => window.viralcut?.getFilePath?.(f) || f.path)
      .filter((p): p is string => typeof p === 'string' && p.length > 0);
    if (directPaths.length === files.length) {
      await importPaths(directPaths);
      return;
    }
    setBusy(true);
    setImportProgress({
      status: 'uploading',
      percent: 1,
      stage: `Uploading ${files.length} file(s)...`,
      detail: files[0]?.name || '',
      source: 'upload',
    });
    try {
      const res = await api.uploadVideos(files, activeProjectId || undefined, (percent, stage, detail) => {
        setImportProgress({
          status: percent >= 100 ? 'completed' : 'uploading',
          percent,
          stage: percent >= 95 && percent < 100 ? 'Probing uploaded video...' : stage,
          detail,
          source: 'upload',
        });
      });
      await refreshVideos();
      if (res.imported.length) {
        setSelectedVideoId(res.imported[0].id);
        showToast('success', `Uploaded & imported ${res.imported.length} file(s)`);
        log(`Uploaded: ${res.imported.map((v) => v.filename).join(', ')}`);
      }
    } catch (err: any) {
      setImportProgress({
        status: 'failed',
        percent: 0,
        stage: 'Upload failed',
        detail: err.message,
        source: 'upload',
      });
      showToast('error', err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleDirectClipToEditor = async () => {
    let targetPath = manualPath.trim();
    if (!targetPath && window.viralcut?.openVideoFiles) {
      const picked = await window.viralcut.openVideoFiles();
      if (picked.length) targetPath = picked[0];
    }
    if (!targetPath) return;
    setBusy(true);
    try {
      const clip = await api.importDirectClip(targetPath, '9:16', activeProjectId || undefined);
      const ep = await api.createEditingProject({ clip_id: clip.id, editing_style: 'normal', aspect_ratio: '9:16' });
      await refreshClips();
      setActiveEditingProject(ep);
      setActiveNav('editor');
      showToast('success', 'Clip loaded directly into Clip Editor!');
    } catch (err: any) {
      showToast('error', err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSourceImport = async () => {
    if (!sourceUrl.trim()) return;
    setBusy(true);
    setImportProgress({
      status: 'downloading',
      percent: downloadPermitted ? 2 : 20,
      stage: downloadPermitted ? `Connecting to ${sourceType.toUpperCase()}...` : 'Fetching metadata...',
      detail: sourceUrl.trim(),
      source: sourceType,
    });
    try {
      const started = await api.importFromSourceAsync({
        project_id: activeProjectId || undefined,
        source_type: sourceType,
        source_reference: sourceUrl.trim(),
        download_permitted: downloadPermitted,
        options: {
          quality: downloadQuality,
          ...(rangeStart.trim() ? { start_time: rangeStart.trim() } : {}),
          ...(rangeEnd.trim() ? { end_time: rangeEnd.trim() } : {}),
        },
      });
      setActiveImportJobId(started.job_id);

      let finalJob: any = null;
      while (true) {
        await new Promise((r) => setTimeout(r, 1000));
        const st = await api.getImportJob(started.job_id);
        setImportProgress({
          status: st.status,
          percent: Number(st.percent ?? 0),
          stage: st.stage || 'Downloading...',
          detail: st.detail || '',
          source: st.source || sourceType,
        });
        if (st.status === 'completed' || st.status === 'failed' || st.status === 'cancelled') {
          finalJob = st;
          break;
        }
      }

      if (finalJob.status === 'cancelled') {
        showToast('info', 'Download cancelled');
        log(`${sourceType.toUpperCase()}: Download cancelled by user`);
        return;
      }
      if (finalJob.status === 'failed') {
        throw new Error(finalJob.error || 'Download failed');
      }

      await refreshVideos();
      if (finalJob.video?.id && finalJob.video?.file_path) {
        setSelectedVideoId(finalJob.video.id);
        showToast('success', `Downloaded & imported "${finalJob.video.filename}"`);
      } else {
        showToast('success', `Imported ${sourceType} metadata`);
      }
      log(`${sourceType.toUpperCase()}: ${finalJob.notes}`);
      setSourceUrl('');
    } catch (err: any) {
      setImportProgress({
        status: 'failed',
        percent: 0,
        stage: `${sourceType.toUpperCase()} import failed`,
        detail: err.message,
        source: sourceType,
      });
      showToast('error', err.message);
      log(`${sourceType.toUpperCase()} Error: ${err.message}`);
    } finally {
      setActiveImportJobId(null);
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Video Import Center</h1>
          <p className="page-subtitle">Import local recordings, folders, pre-cut clips, or authorized platform URLs</p>
        </div>
        <button className="btn" onClick={handleDirectClipToEditor} disabled={busy}>
          <Scissors size={14} /> Open Pre-Cut Clip in Editor
        </button>
      </div>

      <div className="grid-2" style={{ marginBottom: 16 }}>
        {/* Local Import */}
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Local Video Files & Folders</h3>
          <div
            className={`dropzone ${dragging ? 'dragging' : ''}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={handleDrop}
            onClick={handleOpenFiles}
          >
            <Upload size={28} color="#818cf8" style={{ marginBottom: 8 }} />
            <div style={{ fontWeight: 600, marginBottom: 4 }}>
              Drag & drop MP4, MOV, MKV, AVI, WEBM, M4V files here
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              Original source files are never overwritten or deleted.
            </div>
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <button className="btn btn-primary" onClick={handleOpenFiles} disabled={busy}>
              <Upload size={14} /> Select Files
            </button>
            <button className="btn" onClick={handleOpenFolder} disabled={busy}>
              <FolderOpen size={14} /> Import Folder
            </button>
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <input
              className="input"
              placeholder="Or paste local file/folder path (e.g. C:\Videos\stream.mp4)"
              value={manualPath}
              onChange={(e) => setManualPath(e.target.value)}
            />
            <button className="btn" onClick={() => manualPath.trim() && importPaths([manualPath.trim()])} disabled={busy}>
              Import Path
            </button>
          </div>
        </div>

        {/* Source Adapters */}
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>High-Quality Video URL Downloader</h3>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 12 }}>
            {[
              { id: 'youtube', label: 'YouTube', icon: Youtube },
              { id: 'twitch', label: 'Twitch', icon: Tv },
              { id: 'kick', label: 'Kick', icon: Radio },
              { id: 'url', label: 'Any Video URL', icon: Globe },
            ].map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  className={`btn btn-sm ${sourceType === tab.id ? 'btn-primary' : ''}`}
                  onClick={() => setSourceType(tab.id as any)}
                >
                  <Icon size={13} /> {tab.label}
                </button>
              );
            })}
          </div>

          <label className="label">
            {sourceType === 'youtube' && 'YouTube Video / Long Podcast / Shorts / Clip / Live URL'}
            {sourceType === 'twitch' && 'Twitch VOD or Clip URL (Direct High-Quality Download)'}
            {sourceType === 'kick' && 'Kick VOD or Clip URL (Direct High-Quality Download)'}
            {sourceType === 'url' && 'Any Long-Form Video URL (Rumble, Vimeo, X/Twitter, Bilibili, Facebook, MP4/M3U8)'}
          </label>
          <input
            className="input"
            placeholder={
              sourceType === 'youtube'
                ? 'https://www.youtube.com/watch?v=... or /shorts/... or /clip/...'
                : sourceType === 'twitch'
                ? 'https://www.twitch.tv/videos/123456789 or clips.twitch.tv/...'
                : sourceType === 'kick'
                ? 'https://kick.com/channel/videos/... or /clips/...'
                : 'https://rumble.com/... or https://vimeo.com/... or direct .mp4 URL'
            }
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
          />

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginTop: 10, flexWrap: 'wrap' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--text-secondary)' }}>
              <input
                type="checkbox"
                checked={downloadPermitted}
                onChange={(e) => setDownloadPermitted(e.target.checked)}
              />
              Download high-quality video directly via yt-dlp
            </label>
            {downloadPermitted && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>Quality:</span>
                <select
                  className="select"
                  style={{ padding: '4px 8px', fontSize: 12, width: 'auto' }}
                  value={downloadQuality}
                  onChange={(e) => setDownloadQuality(e.target.value as any)}
                >
                  <option value="best">Best Available (Up to 4K / 60fps)</option>
                  <option value="1440p">1440p QHD</option>
                  <option value="1080p">1080p Full HD (Fastest for 3–5h VODs)</option>
                  <option value="720p">720p HD</option>
                </select>
              </div>
            )}
          </div>

          {downloadPermitted && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 10 }}>
              <div>
                <label className="label" style={{ fontSize: 11 }}>
                  Optional Start Time (for 1–5h videos)
                </label>
                <input
                  className="input"
                  style={{ padding: '5px 8px', fontSize: 12 }}
                  placeholder="e.g. 00:30:00 (blank = from start)"
                  value={rangeStart}
                  onChange={(e) => setRangeStart(e.target.value)}
                />
              </div>
              <div>
                <label className="label" style={{ fontSize: 11 }}>
                  Optional End Time
                </label>
                <input
                  className="input"
                  style={{ padding: '5px 8px', fontSize: 12 }}
                  placeholder="e.g. 01:45:00 (blank = to end)"
                  value={rangeEnd}
                  onChange={(e) => setRangeEnd(e.target.value)}
                />
              </div>
            </div>
          )}

          <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
            <button className="btn btn-primary" onClick={handleSourceImport} disabled={busy || !sourceUrl.trim()}>
              <Globe size={14} />{' '}
              {busy
                ? `Downloading${importProgress && importProgress.percent > 0 ? ` (${Math.round(importProgress.percent)}%)` : '...'}`
                : downloadPermitted
                ? 'Download High-Quality & Import'
                : 'Import Metadata / Source'}
            </button>
            <button className="btn" onClick={() => setActiveNav('settings')}>
              <HardDrive size={14} /> Configure OAuth / Drive
            </button>
          </div>

          <p style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 10 }}>
            Supports multi-hour YouTube podcasts, Twitch VODs/clips, Kick VODs/clips, and generic web videos merged in MP4 via FFmpeg.
          </p>
        </div>
      </div>

      {importProgress && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontWeight: 600, fontSize: 13 }}>{importProgress.stage}</span>
              <span
                className={`badge ${
                  importProgress.status === 'completed'
                    ? 'badge-success'
                    : importProgress.status === 'failed'
                    ? 'badge-danger'
                    : 'badge-accent'
                }`}
              >
                {Math.round(importProgress.percent)}%
              </span>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              {activeImportJobId && busy && (
                <button
                  className="btn btn-sm btn-danger"
                  onClick={() => api.cancelImportJob(activeImportJobId).catch(() => {})}
                >
                  Cancel
                </button>
              )}
              {(importProgress.status === 'completed' || importProgress.status === 'failed' || importProgress.status === 'cancelled') && (
                <button className="btn btn-sm" onClick={() => setImportProgress(null)} title="Dismiss progress">
                  <X size={12} />
                </button>
              )}
            </div>
          </div>
          <div
            style={{
              width: '100%',
              height: 10,
              borderRadius: 999,
              background: 'var(--bg-elevated)',
              overflow: 'hidden',
              border: '1px solid var(--border-subtle)',
            }}
          >
            <div
              style={{
                width: `${Math.max(0, Math.min(100, importProgress.percent))}%`,
                height: '100%',
                borderRadius: 999,
                transition: 'width 0.18s ease',
                background:
                  importProgress.status === 'completed'
                    ? '#22c55e'
                    : importProgress.status === 'failed'
                    ? '#ef4444'
                    : 'linear-gradient(90deg, #6366f1, #38bdf8)',
              }}
            />
          </div>
          {importProgress.detail && (
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 6, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {importProgress.detail}
            </div>
          )}
        </div>
      )}

      {importLog.length > 0 && (
        <div className="card">
          <h4 style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8 }}>Import Queue & Status</h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontFamily: 'monospace', fontSize: 11.5, color: 'var(--text-secondary)' }}>
            {importLog.map((line, i) => (
              <div key={i}>{line}</div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
