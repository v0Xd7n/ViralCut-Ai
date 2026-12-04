import React, { useEffect, useRef, useState } from 'react';
import { Sparkles, StopCircle, Check, Download } from 'lucide-react';
import { api, apiUrl } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';
import type { AnalysisJob, TranscriptSegment } from '../types';

function formatClock(sec?: number | null): string {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return '—';
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

const STREAMER_CATS = [
  'funny_moments', 'memes', 'dark_humour', 'sarcasm', 'roasting',
  'rage_moments', 'shocking_moments', 'drama_and_controversies', 'emotional_moments', 'motivational_moments',
];
const PODCAST_CATS = [
  'motivation', 'emotional_moments', 'life_reality', 'money_and_business', 'luxury_and_lifestyle',
  'education_and_learning', 'relationships', 'controversial_opinions', 'storytelling', 'inspirational_moments',
];

export const AIAnalyzerPage: React.FC = () => {
  const { videos, selectedVideoId, setSelectedVideoId, profiles, activeJobs, showToast, setActiveNav } = useStudioStore();
  const [mode, setMode] = useState<'streamer' | 'podcast'>('streamer');
  const [profileId, setProfileId] = useState<string>('');
  const [priorities, setPriorities] = useState<Record<string, string>>({});
  const [sensitivities, setSensitivities] = useState<Record<string, number>>({
    funny_moments: 1.0, memes: 1.0, rage_moments: 1.0, sarcasm: 1.0, emotional_moments: 1.0,
  });
  const [minDuration, setMinDuration] = useState(15);
  const [maxDuration, setMaxDuration] = useState(60);
  const [minScore, setMinScore] = useState(45);
  const [maxClips, setMaxClips] = useState(15);
  const [dupStrategy, setDupStrategy] = useState<'keep_best' | 'remove' | 'keep_all'>('keep_best');
  const [chunkMinutes, setChunkMinutes] = useState(10);
  const [parallelWorkers, setParallelWorkers] = useState(3);
  const [speedPreset, setSpeedPreset] = useState<'turbo' | 'accurate'>('turbo');
  const [whisperModel, setWhisperModel] = useState('base');
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [polledJob, setPolledJob] = useState<AnalysisJob | null>(null);
  const [transcript, setTranscript] = useState<TranscriptSegment[]>([]);
  const [editingSegId, setEditingSegId] = useState<string | null>(null);
  const [editSegText, setEditSegText] = useState('');
  const logsEndRef = useRef<HTMLDivElement | null>(null);

  const video = videos.find((v) => v.id === selectedVideoId) || videos[0] || null;
  const wsJob = currentJobId ? activeJobs[currentJobId] : Object.values(activeJobs).find((j) => j.video_id === video?.id);
  const activeJob =
    wsJob && polledJob && wsJob.id === polledJob.id
      ? {
          ...polledJob,
          ...wsJob,
          logs: (wsJob.logs?.length || 0) >= (polledJob.logs?.length || 0) ? wsJob.logs : polledJob.logs,
          progress: Math.max(wsJob.progress ?? 0, polledJob.progress ?? 0),
        }
      : wsJob || polledJob;

  useEffect(() => {
    setPolledJob(null);
    setCurrentJobId(null);
  }, [video?.id]);

  useEffect(() => {
    if (!video) return;
    api.getTranscript(video.id).then(setTranscript).catch(() => setTranscript([]));
    api.listVideoJobs(video.id).then((jobs) => {
      if (jobs.length) {
        setPolledJob(jobs[0]);
        setCurrentJobId((prev) => prev || jobs[0].id);
      }
    }).catch(() => {});
  }, [video?.id, activeJob?.status]);

  // Poll live backend job every 1.2s while running so %, logs, elapsed time, and ETA always stay live
  useEffect(() => {
    const jid = activeJob?.id || currentJobId;
    if (!jid) return;
    const isRunning = activeJob?.status === 'pending' || activeJob?.status === 'running';
    if (!isRunning) return;
    const timer = setInterval(() => {
      api.getAnalysisJob(jid).then(setPolledJob).catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [activeJob?.id, activeJob?.status, currentJobId]);

  useEffect(() => {
    logsEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [activeJob?.logs?.length]);

  const cats = mode === 'streamer' ? STREAMER_CATS : PODCAST_CATS;

  const handleStart = async () => {
    if (!video) return;
    try {
      const job = await api.startAnalysis(video.id, {
        mode,
        creator_profile_id: profileId || null,
        categories: cats,
        priorities,
        sensitivities,
        min_duration: minDuration,
        max_duration: maxDuration,
        min_viral_score: minScore,
        max_clips: maxClips,
        duplicate_strategy: dupStrategy,
        chunk_minutes: chunkMinutes,
        parallel_workers: parallelWorkers,
        speed_preset: speedPreset,
        whisper_model_size: whisperModel,
      });
      setCurrentJobId(job.id);
      showToast('info', 'AI multimodal analysis started');
    } catch (err: any) {
      showToast('error', err.message);
    }
  };

  const handleCancel = async () => {
    if (!activeJob) return;
    await api.cancelAnalysis(activeJob.id);
    showToast('info', 'Cancellation requested');
  };

  const handleSaveSegment = async (seg: TranscriptSegment) => {
    if (!video) return;
    const updated = await api.updateTranscriptSegment(video.id, seg.id, { text: editSegText });
    setTranscript((prev) => prev.map((s) => (s.id === seg.id ? updated : s)));
    setEditingSegId(null);
    showToast('success', 'Transcript segment updated');
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">AI Content Analyzer</h1>
          <p className="page-subtitle">Multimodal speech, speaker diarization, audio events, scene cuts, face reactions, and context scoring</p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <select
            className="select"
            style={{ width: 250 }}
            value={video?.id || ''}
            onChange={(e) => setSelectedVideoId(e.target.value)}
          >
            {videos.map((v) => (
              <option key={v.id} value={v.id}>{v.filename}</option>
            ))}
          </select>
          {activeJob?.status === 'running' ? (
            <button className="btn btn-danger" onClick={handleCancel}>
              <StopCircle size={14} /> Cancel Analysis
            </button>
          ) : (
            <button className="btn btn-primary" onClick={handleStart} disabled={!video?.file_path}>
              <Sparkles size={14} /> Start AI Analysis
            </button>
          )}
        </div>
      </div>

      <div className="grid-2" style={{ marginBottom: 16 }}>
        {/* Left: Mode, Profile & Sensitivities */}
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Intelligence Mode & Parameters</h3>
          <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
            <button
              className={`btn ${mode === 'streamer' ? 'btn-primary' : ''}`}
              onClick={() => {
                setMode('streamer');
                if (maxDuration === 120) setMaxDuration(60);
              }}
            >
              Streamer Intelligence Mode
            </button>
            <button
              className={`btn ${mode === 'podcast' ? 'btn-primary' : ''}`}
              onClick={() => {
                setMode('podcast');
                setMinDuration(20);
                setMaxDuration(90);
              }}
            >
              Podcast Intelligence Mode
            </button>
          </div>
          {mode === 'podcast' && (
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginBottom: 10, padding: '6px 10px', borderRadius: 6, background: 'var(--bg-elevated)' }}>
              Full-Conversation Mode active: extracts a balanced mix of short punchy clips (20–35s), advice/opinions (30–55s), and complete stories (60–90s max).
            </div>
          )}

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 12 }}>
            <div>
              <label className="label">Creator Profile</label>
              <select className="select" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                <option value="">None (Use Custom Settings)</option>
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>{p.creator_name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Duplicate Handling</label>
              <select className="select" value={dupStrategy} onChange={(e) => setDupStrategy(e.target.value as any)}>
                <option value="keep_best">Keep Best-Scoring Version</option>
                <option value="remove">Remove Duplicates</option>
                <option value="keep_all">Keep All Variations</option>
              </select>
            </div>
            <div>
              <label className="label">Min Clip Duration (s)</label>
              <input className="input" type="number" value={minDuration} onChange={(e) => setMinDuration(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Max Clip Duration (s)</label>
              <input className="input" type="number" value={maxDuration} onChange={(e) => setMaxDuration(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Min Viral Score (0-100)</label>
              <input className="input" type="number" value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Max Clips to Generate</label>
              <input className="input" type="number" value={maxClips} onChange={(e) => setMaxClips(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Parallel Batch Size (min)</label>
              <select className="select" value={chunkMinutes} onChange={(e) => setChunkMinutes(Number(e.target.value))}>
                <option value={5}>5 min batches (00:00-05:00...)</option>
                <option value={10}>10 min batches (00:00-10:00...)</option>
                <option value={15}>15 min batches (00:00-15:00...)</option>
              </select>
            </div>
            <div>
              <label className="label">Parallel Workers</label>
              <select className="select" value={parallelWorkers} onChange={(e) => setParallelWorkers(Number(e.target.value))}>
                <option value={2}>2 Concurrent Batches</option>
                <option value={3}>3 Concurrent Batches (Fast)</option>
                <option value={4}>4 Concurrent Batches (Max CPU)</option>
              </select>
            </div>
            <div>
              <label className="label">Transcription Speed</label>
              <select className="select" value={speedPreset} onChange={(e) => setSpeedPreset(e.target.value as any)}>
                <option value="turbo">Turbo (Best for 2-3h videos)</option>
                <option value="accurate">Accurate (Beam 5)</option>
              </select>
            </div>
            <div>
              <label className="label">Whisper Model</label>
              <select className="select" value={whisperModel} onChange={(e) => setWhisperModel(e.target.value)}>
                <option value="tiny">tiny (Fastest)</option>
                <option value="base">base (Balanced)</option>
                <option value="small">small (Higher accuracy)</option>
              </select>
            </div>
          </div>

          <label className="label">Category Priorities</label>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, maxHeight: 200, overflowY: 'auto' }}>
            {cats.map((c) => (
              <div key={c} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '5px 8px', background: 'var(--bg-elevated)', borderRadius: 6 }}>
                <span style={{ fontSize: 11.5 }}>{c.replace(/_/g, ' ')}</span>
                <select
                  className="select"
                  style={{ width: 90, padding: '3px 6px', fontSize: 11 }}
                  value={priorities[c] || 'medium'}
                  onChange={(e) => setPriorities({ ...priorities, [c]: e.target.value })}
                >
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </select>
              </div>
            ))}
          </div>

          {mode === 'streamer' && (
            <div style={{ marginTop: 12 }}>
              <label className="label">Streamer Sensitivity Controls</label>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                {['funny_moments', 'memes', 'rage_moments', 'sarcasm'].map((k) => (
                  <div key={k}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
                      <span>{k.replace(/_/g, ' ')}</span>
                      <span>{(sensitivities[k] ?? 1).toFixed(1)}x</span>
                    </div>
                    <input
                      type="range"
                      min="0.4"
                      max="1.8"
                      step="0.1"
                      value={sensitivities[k] ?? 1.0}
                      onChange={(e) => setSensitivities({ ...sensitivities, [k]: Number(e.target.value) })}
                      style={{ width: '100%' }}
                    />
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Right: Preview + Live Progress & Logs */}
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 10 }}>Video & Analysis Progress</h3>
          {video?.file_path && (
            <video
              key={video.id}
              src={apiUrl(`/videos/${video.id}/stream`)}
              controls
              style={{ width: '100%', maxHeight: 220, borderRadius: 8, background: '#000', marginBottom: 12 }}
            />
          )}

          <div style={{ padding: 12, background: 'var(--bg-elevated)', borderRadius: 8, marginBottom: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <span style={{ fontWeight: 600 }}>Stage: {activeJob?.current_stage || 'idle'}</span>
              <span style={{ fontWeight: 700, color: '#818cf8' }}>{(activeJob?.progress ?? 0).toFixed(1)}%</span>
            </div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${activeJob?.progress ?? 0}%` }} />
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 7 }}>
              <span>Elapsed: <strong>{formatClock(activeJob?.elapsed_seconds)}</strong></span>
              <span>
                Est. Remaining:{' '}
                <strong>
                  {activeJob?.status === 'completed'
                    ? '00:00 (Done)'
                    : activeJob?.eta_seconds != null
                    ? `~${formatClock(activeJob.eta_seconds)}`
                    : 'Calculating...'}
                </strong>
              </span>
            </div>
            {activeJob?.status === 'completed' && (
              <button className="btn btn-sm btn-primary" style={{ marginTop: 10 }} onClick={() => setActiveNav('moments')}>
                View Detected Moments →
              </button>
            )}
          </div>

          <label className="label">Processing Logs (Live Backend Stream)</label>
          <div style={{ height: 170, overflowY: 'auto', background: '#07090d', borderRadius: 7, padding: 10, fontFamily: 'monospace', fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.45 }}>
            {activeJob?.logs?.length ? (
              <>
                {activeJob.logs.map((l, i) => (
                  <div key={i}>{l}</div>
                ))}
                <div ref={logsEndRef} />
              </>
            ) : (
              'Waiting to start analysis...'
            )}
          </div>
        </div>
      </div>

      {/* Transcript Editor */}
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <h3 style={{ fontSize: 14, fontWeight: 600 }}>Timestamped Transcript & Speaker Diarization ({transcript.length} segments)</h3>
          {video && (
            <div style={{ display: 'flex', gap: 6 }}>
              <a className="btn btn-sm" href={apiUrl(`/videos/${video.id}/transcript/export?format=srt`)} download={`${video.filename}.srt`}>
                <Download size={12} /> Export SRT
              </a>
              <a className="btn btn-sm" href={apiUrl(`/videos/${video.id}/transcript/export?format=vtt`)} download={`${video.filename}.vtt`}>
                <Download size={12} /> Export VTT
              </a>
            </div>
          )}
        </div>
        {transcript.length === 0 ? (
          <p style={{ color: 'var(--text-muted)' }}>No transcript generated yet for this video.</p>
        ) : (
          <div style={{ maxHeight: 240, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 6 }}>
            {transcript.map((seg) => (
              <div key={seg.id} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '7px 10px', background: 'var(--bg-elevated)', borderRadius: 7 }}>
                <span className="badge">{seg.start_time.toFixed(1)}s–{seg.end_time.toFixed(1)}s</span>
                <span className="badge badge-accent">{seg.speaker_id}</span>
                {editingSegId === seg.id ? (
                  <>
                    <input className="input" value={editSegText} onChange={(e) => setEditSegText(e.target.value)} />
                    <button className="btn btn-sm btn-primary" onClick={() => handleSaveSegment(seg)}><Check size={12} /></button>
                  </>
                ) : (
                  <div
                    style={{ flex: 1, cursor: 'pointer' }}
                    title="Click to correct transcript text"
                    onClick={() => {
                      setEditingSegId(seg.id);
                      setEditSegText(seg.text);
                    }}
                  >
                    {seg.text}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
