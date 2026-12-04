import React, { useEffect, useState } from 'react';
import { Download, FolderOpen, RefreshCw, StopCircle } from 'lucide-react';
import { api } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';

const ALL_RATIOS = ['9:16', '1:1', '4:5', '4:3', '16:9', '3:4'];

export const ExportCenterPage: React.FC = () => {
  const { clips, editingProjects, activeEditingProject, exports, refreshExports, refreshClips, showToast } =
    useStudioStore();
  const [selectedProjects, setSelectedProjects] = useState<string[]>(() =>
    activeEditingProject ? [activeEditingProject.id] : editingProjects[0] ? [editingProjects[0].id] : []
  );
  const [selectedClipIds, setSelectedClipIds] = useState<string[]>([]);
  const [selectedRatios, setSelectedRatios] = useState<string[]>(() => [
    activeEditingProject?.edit_configuration?.aspect_ratio || '9:16',
  ]);
  const [resolution, setResolution] = useState('1080p');
  const [format, setFormat] = useState<'mp4' | 'mov'>('mp4');
  const [codec, setCodec] = useState<'h264' | 'h265'>('h264');
  const [fps, setFps] = useState(30);
  const [bitrate, setBitrate] = useState('8M');
  const [normalizeAudio, setNormalizeAudio] = useState(true);
  const [template, setTemplate] = useState('{title}_{ratio}_{index}');
  const [outputDir, setOutputDir] = useState('');
  const [busy, setBusy] = useState(false);

  // Sync selection when entering from Clip Editor
  useEffect(() => {
    if (activeEditingProject) {
      setSelectedProjects((prev) => (prev.length ? prev : [activeEditingProject.id]));
      const ar = activeEditingProject.edit_configuration?.aspect_ratio;
      if (ar) setSelectedRatios([ar]);
    }
  }, [activeEditingProject?.id]);

  // Poll export queue every 1.5s whenever any export is active so UI always updates even if WS reconnects
  useEffect(() => {
    const hasActive = exports.some((e) => ['waiting', 'processing', 'rendering'].includes(e.status));
    if (!hasActive) return;
    const t = setInterval(() => {
      refreshExports().catch(() => {});
    }, 1500);
    return () => clearInterval(t);
  }, [exports]);

  const uneditedClips = clips.filter((c) => !editingProjects.some((ep) => ep.clip_id === c.id));

  const toggleProject = (id: string) =>
    setSelectedProjects((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  const toggleClip = (id: string) =>
    setSelectedClipIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  const toggleRatio = (r: string) =>
    setSelectedRatios((prev) => (prev.includes(r) ? prev.filter((x) => x !== r) : [...prev, r]));

  const handleBatchEnqueue = async () => {
    if (!selectedRatios.length) {
      showToast('error', 'Select at least one Aspect Ratio');
      return;
    }
    setBusy(true);
    try {
      const targetEpIds = [...selectedProjects];
      // Auto-create editing projects for any directly selected clips
      for (const cid of selectedClipIds) {
        const ep = await api.createEditingProject({ clip_id: cid, aspect_ratio: selectedRatios[0] });
        targetEpIds.push(ep.id);
      }
      if (targetEpIds.length === 0) {
        if (activeEditingProject) {
          targetEpIds.push(activeEditingProject.id);
        } else if (editingProjects.length > 0) {
          targetEpIds.push(editingProjects[0].id);
        } else if (clips.length > 0) {
          const ep = await api.createEditingProject({ clip_id: clips[0].id, aspect_ratio: selectedRatios[0] });
          targetEpIds.push(ep.id);
        }
      }
      if (!targetEpIds.length) {
        showToast('error', 'Generate or import a clip first before exporting');
        return;
      }

      const items: any[] = [];
      for (const epId of targetEpIds) {
        for (const ratio of selectedRatios) {
          items.push({
            editing_project_id: epId,
            aspect_ratio: ratio,
            resolution,
            format,
            codec,
            fps,
            video_bitrate: bitrate,
            audio_normalize: normalizeAudio,
            filename_template: template || '{title}_{ratio}_{index}',
            output_dir: outputDir.trim() || null,
          });
        }
      }
      await api.enqueueExports(items);
      await Promise.all([refreshExports(), refreshClips()]);
      showToast('success', `Queued ${items.length} export job(s)`);
    } catch (err: any) {
      showToast('error', err.message || 'Failed starting export');
    } finally {
      setBusy(false);
    }
  };

  const totalTargets = selectedProjects.length + selectedClipIds.length || (editingProjects.length || clips.length ? 1 : 0);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Batch Export Center</h1>
          <p className="page-subtitle">Render head-tracked, captioned clips across multiple aspect ratios</p>
        </div>
        <button className="btn btn-primary" onClick={handleBatchEnqueue} disabled={busy || totalTargets === 0}>
          <Download size={14} /> {busy ? 'Queueing...' : `Start Batch Render (${totalTargets * selectedRatios.length} jobs)`}
        </button>
      </div>

      <div className="grid-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 10 }}>1. Select Clips / Editing Projects</h3>
          {editingProjects.length === 0 && uneditedClips.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>Generate a clip from Detected Moments or import a clip first.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 200, overflowY: 'auto' }}>
              {editingProjects.map((ep) => (
                <label key={ep.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px', background: 'var(--bg-elevated)', borderRadius: 6, cursor: 'pointer' }}>
                  <input type="checkbox" checked={selectedProjects.includes(ep.id)} onChange={() => toggleProject(ep.id)} />
                  <span style={{ fontWeight: 600 }}>{ep.title}</span>
                  <span className="badge" style={{ marginLeft: 'auto' }}>v{ep.version}</span>
                </label>
              ))}
              {uneditedClips.map((c) => (
                <label key={c.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px', background: 'var(--bg-elevated)', borderRadius: 6, cursor: 'pointer' }}>
                  <input type="checkbox" checked={selectedClipIds.includes(c.id)} onChange={() => toggleClip(c.id)} />
                  <span style={{ fontWeight: 600 }}>{c.name}</span>
                  <span className="badge badge-accent" style={{ marginLeft: 'auto' }}>Raw Clip ({c.duration.toFixed(1)}s)</span>
                </label>
              ))}
            </div>
          )}

          <h3 style={{ fontSize: 14, fontWeight: 600, marginTop: 14, marginBottom: 8 }}>2. Aspect Ratios</h3>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {ALL_RATIOS.map((r) => (
              <button key={r} className={`btn btn-sm ${selectedRatios.includes(r) ? 'btn-primary' : ''}`} onClick={() => toggleRatio(r)}>
                {r}
              </button>
            ))}
          </div>
        </div>

        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 10 }}>3. Encoding & Output Settings</h3>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <label className="label">Resolution</label>
              <select className="select" value={resolution} onChange={(e) => setResolution(e.target.value)}>
                <option value="720p">720p HD</option>
                <option value="1080p">1080p Full HD</option>
                <option value="1440p">1440p QHD</option>
                <option value="4k">4K UHD</option>
              </select>
            </div>
            <div>
              <label className="label">Format & Codec</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <select className="select" value={format} onChange={(e) => setFormat(e.target.value as any)}>
                  <option value="mp4">MP4</option>
                  <option value="mov">MOV</option>
                </select>
                <select className="select" value={codec} onChange={(e) => setCodec(e.target.value as any)}>
                  <option value="h264">H.264</option>
                  <option value="h265">H.265</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">FPS</label>
              <input className="input" type="number" value={fps} onChange={(e) => setFps(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Video Bitrate</label>
              <input className="input" value={bitrate} onChange={(e) => setBitrate(e.target.value)} />
            </div>
          </div>

          <div style={{ marginTop: 10 }}>
            <label className="label">Filename Template</label>
            <input className="input" value={template} onChange={(e) => setTemplate(e.target.value)} />
          </div>

          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            <input className="input" placeholder="Default storage/exports directory" value={outputDir} onChange={(e) => setOutputDir(e.target.value)} />
            <button
              className="btn"
              onClick={async () => {
                const picked = await window.viralcut?.selectOutputDir?.();
                if (picked) setOutputDir(picked);
              }}
            >
              <FolderOpen size={14} /> Browse
            </button>
          </div>

          <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 12 }}>
            <input type="checkbox" checked={normalizeAudio} onChange={(e) => setNormalizeAudio(e.target.checked)} />
            Normalize speech loudness (-14 LUFS) & peak protection
          </label>
        </div>
      </div>

      {/* Export Queue */}
      <div className="card">
        <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Export Queue ({exports.length})</h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {exports.map((job) => (
            <div key={job.id} style={{ padding: 12, background: 'var(--bg-elevated)', borderRadius: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <div>
                  <div style={{ fontWeight: 600 }}>{job.output_path.split(/[\\/]/).pop()}</div>
                  <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
                    {job.aspect_ratio} • {job.resolution} • {job.codec.toUpperCase()} • {job.fps} fps
                    {job.render_speed ? ` • Speed: ${job.render_speed}` : ''}
                    {job.eta_seconds ? ` • ETA: ${job.eta_seconds}s` : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <span className={`badge ${job.status === 'completed' ? 'badge-success' : job.status === 'failed' ? 'badge-warning' : 'badge-accent'}`}>
                    {job.status} ({job.progress}%)
                  </span>
                  {(job.status === 'waiting' || job.status === 'rendering') && (
                    <button className="btn btn-sm btn-danger" onClick={() => api.cancelExport(job.id).then(refreshExports)}>
                      <StopCircle size={12} /> Cancel
                    </button>
                  )}
                  {(job.status === 'failed' || job.status === 'cancelled') && (
                    <button className="btn btn-sm" onClick={() => api.retryExport(job.id).then(refreshExports)}>
                      <RefreshCw size={12} /> Retry
                    </button>
                  )}
                  {job.status === 'completed' && window.viralcut?.showInFolder && (
                    <button className="btn btn-sm" onClick={() => window.viralcut?.showInFolder(job.output_path)}>
                      <FolderOpen size={12} /> Open
                    </button>
                  )}
                </div>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${job.progress}%` }} />
              </div>
              {job.error_message && <div style={{ fontSize: 11.5, color: '#fca5a5', marginTop: 6 }}>{job.error_message}</div>}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
