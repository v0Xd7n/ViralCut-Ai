import React, { useMemo, useState } from 'react';
import { Film, Play, Search, Sparkles, Trash2 } from 'lucide-react';
import { api, apiUrl } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';

function formatDuration(sec: number): string {
  const s = Math.floor(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}` : `${m}:${String(rem).padStart(2, '0')}`;
}

export const VideoLibraryPage: React.FC = () => {
  const { videos, selectedVideoId, setSelectedVideoId, setActiveNav, refreshVideos, showToast } = useStudioStore();
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [sortBy, setSortBy] = useState('date_desc');

  const filtered = useMemo(() => {
    return videos
      .filter((v) => {
        if (sourceFilter !== 'all' && v.source_type !== sourceFilter) return false;
        if (statusFilter !== 'all' && v.processing_status !== statusFilter) return false;
        if (search.trim() && !v.filename.toLowerCase().includes(search.toLowerCase())) return false;
        return true;
      })
      .sort((a, b) => {
        if (sortBy === 'duration_desc') return b.duration - a.duration;
        if (sortBy === 'name_asc') return a.filename.localeCompare(b.filename);
        return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
      });
  }, [videos, search, sourceFilter, statusFilter, sortBy]);

  const activeVideo = videos.find((v) => v.id === selectedVideoId) || filtered[0] || null;

  const handleDelete = async (id: string) => {
    await api.deleteVideo(id);
    await refreshVideos();
    showToast('info', 'Removed project reference (original source file preserved)');
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Video Library</h1>
          <p className="page-subtitle">Unified media catalog across local files and authorized external sources</p>
        </div>
        <button className="btn btn-primary" onClick={() => setActiveNav('import')}>
          + Import Videos
        </button>
      </div>

      {/* Filter Bar */}
      <div className="card" style={{ marginBottom: 16, display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
        <div style={{ position: 'relative', flex: '1 1 220px' }}>
          <Search size={14} style={{ position: 'absolute', left: 10, top: 9, color: 'var(--text-muted)' }} />
          <input
            className="input"
            style={{ paddingLeft: 30 }}
            placeholder="Search filename..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select className="select" style={{ width: 150 }} value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)}>
          <option value="all">All Sources</option>
          <option value="local">Local</option>
          <option value="youtube">YouTube</option>
          <option value="twitch">Twitch</option>
          <option value="kick">Kick</option>
          <option value="google_drive">Google Drive</option>
        </select>
        <select className="select" style={{ width: 150 }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="all">All Statuses</option>
          <option value="imported">Imported</option>
          <option value="analyzing">Analyzing</option>
          <option value="analyzed">Analyzed</option>
          <option value="failed">Failed</option>
        </select>
        <select className="select" style={{ width: 150 }} value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
          <option value="date_desc">Newest First</option>
          <option value="duration_desc">Longest Duration</option>
          <option value="name_asc">Name A-Z</option>
        </select>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: activeVideo ? '1fr 370px' : '1fr', gap: 16 }}>
        <div className="grid-3">
          {filtered.length === 0 ? (
            <div className="card" style={{ gridColumn: '1 / -1', textAlign: 'center', padding: 40 }}>
              <Film size={32} color="var(--text-muted)" style={{ marginBottom: 8 }} />
              <div style={{ fontWeight: 600 }}>No videos match your filters</div>
              <p style={{ color: 'var(--text-secondary)', marginTop: 4 }}>Import a local video or VOD to get started.</p>
            </div>
          ) : (
            filtered.map((v) => (
              <div
                key={v.id}
                className="card"
                style={{
                  cursor: 'pointer',
                  borderColor: activeVideo?.id === v.id ? 'var(--accent)' : undefined,
                  padding: 12,
                }}
                onClick={() => setSelectedVideoId(v.id)}
              >
                <div
                  style={{
                    height: 145,
                    borderRadius: 7,
                    background: '#05070b',
                    overflow: 'hidden',
                    position: 'relative',
                    marginBottom: 10,
                    display: 'grid',
                    placeItems: 'center',
                  }}
                >
                  {v.thumbnail_path ? (
                    <img
                      src={apiUrl(`/videos/${v.id}/thumbnail`)}
                      alt={v.filename}
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                    />
                  ) : (
                    <Film size={28} color="var(--text-muted)" />
                  )}
                  <span className="badge" style={{ position: 'absolute', bottom: 6, right: 6, background: 'rgba(0,0,0,0.78)' }}>
                    {formatDuration(v.duration)}
                  </span>
                </div>
                <div style={{ fontWeight: 600, marginBottom: 4, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {v.filename}
                </div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
                  <span className="badge badge-accent">{v.source_type}</span>
                  <span className={`badge ${v.processing_status === 'analyzed' ? 'badge-success' : ''}`}>
                    {v.processing_status}
                  </span>
                  <span className="badge">{v.moments_count} moments</span>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    {v.width}x{v.height} • {v.fps} fps
                  </span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedVideoId(v.id);
                        setActiveNav('analyzer');
                      }}
                    >
                      <Sparkles size={12} /> Analyze
                    </button>
                    <button
                      className="btn btn-sm btn-danger"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDelete(v.id);
                      }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              </div>
            ))
          )}
        </div>

        {/* Preview & Metadata Inspector */}
        {activeVideo && (
          <div className="card" style={{ height: 'fit-content', position: 'sticky', top: 0 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 10 }}>Video Preview & Metadata</h3>
            {activeVideo.file_path ? (
              <video
                key={activeVideo.id}
                src={apiUrl(`/videos/${activeVideo.id}/stream`)}
                controls
                style={{ width: '100%', borderRadius: 8, background: '#000', maxHeight: 220, marginBottom: 12 }}
              />
            ) : (
              <div style={{ padding: 24, textAlign: 'center', background: '#07090d', borderRadius: 8, marginBottom: 12, color: 'var(--text-muted)' }}>
                Metadata-only source ({activeVideo.source_type}). Attach local file to preview & analyze.
              </div>
            )}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, fontSize: 12 }}>
              <div><span style={{ color: 'var(--text-muted)' }}>Resolution:</span> {activeVideo.width}×{activeVideo.height}</div>
              <div><span style={{ color: 'var(--text-muted)' }}>FPS:</span> {activeVideo.fps}</div>
              <div><span style={{ color: 'var(--text-muted)' }}>Video Codec:</span> {activeVideo.codec || '—'}</div>
              <div><span style={{ color: 'var(--text-muted)' }}>Audio Codec:</span> {activeVideo.audio_codec || 'None'}</div>
              <div><span style={{ color: 'var(--text-muted)' }}>Size:</span> {(activeVideo.file_size / (1024 * 1024)).toFixed(1)} MB</div>
              <div><span style={{ color: 'var(--text-muted)' }}>Clips:</span> {activeVideo.clips_count}</div>
            </div>
            {activeVideo.source_notes && (
              <p style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 10 }}>{activeVideo.source_notes}</p>
            )}
            <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
              <button className="btn btn-primary" style={{ flex: 1 }} onClick={() => setActiveNav('analyzer')}>
                <Play size={13} /> Open in AI Analyzer
              </button>
              <button className="btn" onClick={() => setActiveNav('moments')}>
                Moments ({activeVideo.moments_count})
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
