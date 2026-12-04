import React from 'react';
import {
  Activity,
  Cpu,
  Film,
  FolderPlus,
  Scissors,
  Sparkles,
  Upload,
  CheckCircle2,
  Clock,
} from 'lucide-react';
import { useStudioStore } from '../stores/useStudioStore';

export const DashboardPage: React.FC = () => {
  const { stats, health, setActiveNav, projects } = useStudioStore();

  const metrics = [
    { label: 'Imported Videos', value: stats?.total_imported_videos ?? 0, icon: Film, color: '#6366f1' },
    { label: 'Analyzed Hours', value: `${stats?.total_analyzed_hours ?? 0}h`, icon: Clock, color: '#38bdf8' },
    { label: 'Detected Moments', value: stats?.total_detected_moments ?? 0, icon: Sparkles, color: '#f59e0b' },
    { label: 'Generated Clips', value: stats?.total_generated_clips ?? 0, icon: Scissors, color: '#22c55e' },
    { label: 'Pending Jobs', value: stats?.pending_jobs ?? 0, icon: Activity, color: '#ec4899' },
    { label: 'Completed Exports', value: stats?.completed_exports ?? 0, icon: CheckCircle2, color: '#10b981' },
  ];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Studio Dashboard</h1>
          <p className="page-subtitle">Real-time overview of your workspace, AI pipeline, and hardware status</p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn" onClick={() => setActiveNav('import')}>
            <Upload size={14} /> Import Media
          </button>
          <button className="btn btn-primary" onClick={() => setActiveNav('analyzer')}>
            <Sparkles size={14} /> Run AI Analyzer
          </button>
        </div>
      </div>

      {/* Hardware & Engine Status Bar */}
      <div className="card" style={{ marginBottom: 16, display: 'flex', flexWrap: 'wrap', gap: 16, alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <Cpu size={18} color="#818cf8" />
          <div>
            <div style={{ fontWeight: 600 }}>
              {health?.gpu?.device_name || 'Detecting compute device...'}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
              {health?.gpu?.cuda_available
                ? `CUDA Active • ${health.gpu.free_vram_mb} MB free / ${health.gpu.total_vram_mb} MB VRAM`
                : 'CPU Execution Mode'}
              {health?.nvenc_available ? ' • NVENC Hardware Encode Ready' : ''}
            </div>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className={`badge ${health?.ffmpeg_available ? 'badge-success' : 'badge-warning'}`}>
            FFmpeg: {health?.ffmpeg_available ? 'Ready' : 'Not Found'}
          </span>
          <span className="badge">
            Storage Free: {health?.storage?.free_gb ?? '—'} GB
          </span>
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid-4" style={{ marginBottom: 18 }}>
        {metrics.map((m) => {
          const Icon = m.icon;
          return (
            <div key={m.label} className="card">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
                <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{m.label}</span>
                <Icon size={16} color={m.color} />
              </div>
              <div style={{ fontSize: 24, fontWeight: 700 }}>{m.value}</div>
            </div>
          );
        })}
      </div>

      <div className="grid-2">
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600 }}>Recent Projects</h3>
            <button className="btn btn-sm" onClick={() => setActiveNav('history')}>
              <FolderPlus size={13} /> Manage
            </button>
          </div>
          {projects.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>No projects yet.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {projects.slice(0, 5).map((p) => (
                <div
                  key={p.id}
                  style={{
                    padding: '10px 12px',
                    borderRadius: 8,
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-subtle)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{p.name}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                      {p.video_count} videos • {p.clip_count} clips
                    </div>
                  </div>
                  <button className="btn btn-sm" onClick={() => setActiveNav('library')}>
                    Open
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Recent Activity</h3>
          {!stats?.recent_activity?.length ? (
            <p style={{ color: 'var(--text-muted)' }}>Import a video or run AI analysis to see live activity.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {stats.recent_activity.map((a, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: '8px 10px',
                    borderRadius: 7,
                    background: 'var(--bg-elevated)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 500 }}>{a.title}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      {new Date(a.timestamp).toLocaleString()}
                    </div>
                  </div>
                  <span className={`badge ${a.status === 'completed' || a.status === 'analyzed' ? 'badge-success' : ''}`}>
                    {a.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
