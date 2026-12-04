import React, { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Check, Edit3, Heart, Layers, Play, Plus, Scissors, Sparkles, ThumbsDown, ThumbsUp, Trash2, Wand2, X } from 'lucide-react';
import { api, apiUrl } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';
import type { DetectedMoment } from '../types';

interface MergePartDraft {
  uid: string;
  moment_id?: string | null;
  video_id: string;
  start_time: number;
  end_time: number;
  role: string;
  label: string;
  transcript: string;
}

export const DetectedMomentsPage: React.FC = () => {
  const { moments, videos, selectedVideoId, refreshMoments, refreshClips, setActiveEditingProject, setActiveNav, showToast } =
    useStudioStore();
  const [filterVideo, setFilterVideo] = useState<string>(selectedVideoId || 'all');
  const [minScore, setMinScore] = useState(0);
  const [editingMomentId, setEditingMomentId] = useState<string | null>(null);
  const [editStart, setEditStart] = useState(0);
  const [editEnd, setEditEnd] = useState(0);
  const [editCat, setEditCat] = useState('');
  const [titleStudioMoment, setTitleStudioMoment] = useState<DetectedMoment | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [mergeParts, setMergeParts] = useState<MergePartDraft[]>([]);
  const [mergeTitle, setMergeTitle] = useState('');
  const [mergingBusy, setMergingBusy] = useState(false);

  const filtered = useMemo(() => {
    return moments.filter((m) => {
      if (filterVideo !== 'all' && m.video_id !== filterVideo) return false;
      if (m.viral_score < minScore) return false;
      return true;
    });
  }, [moments, filterVideo, minScore]);

  const handleGenerateClip = async (m: DetectedMoment, openInEditor = false) => {
    setBusyId(m.id);
    try {
      const clip = await api.generateClip(m.id, {
        start_time: m.start_time,
        end_time: m.end_time,
        aspect_ratio: '9:16',
        variation_type: m.editing_style === 'aggressive' ? 'fast_paced' : 'clean',
        name: m.suggested_title || m.primary_category,
      });
      await refreshClips();
      if (openInEditor) {
        const ep = await api.createEditingProject({
          clip_id: clip.id,
          title: m.suggested_title || clip.name,
          editing_style: m.editing_style || 'normal',
          aspect_ratio: '9:16',
        });
        setActiveEditingProject(ep);
        setActiveNav('editor');
      } else {
        showToast('success', `Generated clip "${clip.name}"`);
      }
    } catch (err: any) {
      showToast('error', err.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleVariations = async (m: DetectedMoment) => {
    setBusyId(m.id);
    try {
      const clip = await api.generateClip(m.id, { aspect_ratio: '9:16', variation_type: 'clean' });
      const vars = await api.createVariations(clip.id);
      await refreshClips();
      showToast('success', `Created ${vars.length + 1} variations for "${m.suggested_title}"`);
    } catch (err: any) {
      showToast('error', err.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveTimestamps = async (m: DetectedMoment) => {
    await api.updateMoment(m.id, { start_time: editStart, end_time: editEnd, primary_category: editCat });
    await refreshMoments();
    setEditingMomentId(null);
    showToast('success', 'Moment timestamps & category updated');
  };

  const handleSelectTitle = async (m: DetectedMoment, titleText: string) => {
    const updated = await api.updateMoment(m.id, { suggested_title: titleText });
    await refreshMoments();
    setTitleStudioMoment(updated);
    showToast('success', 'Selected title saved to moment');
  };

  const activeMashupVideoId =
    mergeParts[0]?.video_id || (filterVideo !== 'all' ? filterVideo : filtered[0]?.video_id || videos[0]?.id || '');

  const handleAddPartToMerge = (m: DetectedMoment) => {
    if (mergeParts.length > 0 && mergeParts[0].video_id !== m.video_id) {
      showToast('error', 'Clear current merge queue before picking parts from a different video.');
      return;
    }
    const storyParts = ((m.speaker_info as any)?.story_parts || []) as Array<{
      start_time: number;
      end_time: number;
      role?: string;
      text?: string;
    }>;
    if (storyParts.length >= 2) {
      const expanded: MergePartDraft[] = storyParts.map((sp, i) => ({
        uid: `${m.id}_sp_${i}_${Date.now()}_${Math.random().toString(36).slice(2, 5)}`,
        moment_id: m.id,
        video_id: m.video_id,
        start_time: Number(Number(sp.start_time).toFixed(1)),
        end_time: Number(Number(sp.end_time).toFixed(1)),
        role: sp.role || (i === 0 ? 'SETUP' : 'RESOLUTION'),
        label: m.suggested_title || m.primary_category.replace(/_/g, ' '),
        transcript: (sp.text || m.transcript || '').slice(0, 140),
      }));
      setMergeParts((prev) => [...prev, ...expanded]);
    } else {
      const maxPartDur = 14.0;
      const s = Number(m.start_time.toFixed(1));
      const e = Number((m.duration > maxPartDur ? Math.min(m.end_time, s + maxPartDur) : m.end_time).toFixed(1));
      setMergeParts((prev) => [
        ...prev,
        {
          uid: `${m.id}_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          moment_id: m.id,
          video_id: m.video_id,
          start_time: s,
          end_time: e,
          role: prev.length === 0 ? 'HOOK' : 'HIGHLIGHT',
          label: m.suggested_title || m.primary_category.replace(/_/g, ' '),
          transcript: (m.transcript || '').slice(0, 140),
        },
      ]);
    }
    if (!mergeTitle) {
      setMergeTitle(`${(m.suggested_title || m.primary_category).slice(0, 38)} (Mashup)`);
    }
  };

  const handleAutoSmartMashup = async () => {
    if (!activeMashupVideoId) {
      showToast('error', 'Select or analyze a video first.');
      return;
    }
    setMergingBusy(true);
    try {
      const plan = await api.suggestMashup(activeMashupVideoId);
      setMergeTitle(plan.title);
      setMergeParts(
        plan.parts.map((p, idx) => ({
          uid: `auto_${idx}_${Date.now()}`,
          moment_id: p.moment_id,
          video_id: plan.video_id,
          start_time: p.start_time,
          end_time: p.end_time,
          role: p.role,
          label: p.label,
          transcript: p.transcript,
        }))
      );
      showToast('success', `AI picked ${plan.parts.length} parts (${plan.total_duration.toFixed(1)}s) — trim or reorder before cutting!`);
    } catch (err: any) {
      showToast('error', err.message || 'Could not build smart mashup');
    } finally {
      setMergingBusy(false);
    }
  };

  const handleMergeAndBuildClip = async (openInEditor: boolean) => {
    if (!mergeParts.length) return;
    setMergingBusy(true);
    try {
      const clip = await api.mergeMomentParts({
        video_id: mergeParts[0].video_id,
        parts: mergeParts.map((p) => ({
          moment_id: p.moment_id || undefined,
          start_time: Number(p.start_time),
          end_time: Number(p.end_time),
        })),
        name: mergeTitle.trim() || `Merged Clip (${mergeParts.length} parts)`,
        aspect_ratio: '9:16',
        variation_type: 'fast_paced',
        opening_style: 'natural_hook',
      });
      await refreshClips();
      setMergeParts([]);
      setMergeTitle('');
      if (openInEditor) {
        const ep = await api.createEditingProject({
          clip_id: clip.id,
          title: clip.name,
          editing_style: 'aggressive',
          aspect_ratio: '9:16',
        });
        setActiveEditingProject(ep);
        setActiveNav('editor');
      } else {
        showToast('success', `Merged ${mergeParts.length} parts into "${clip.name}"`);
      }
    } catch (err: any) {
      showToast('error', err.message || 'Merge failed');
    } finally {
      setMergingBusy(false);
    }
  };

  const totalMergeDur = mergeParts.reduce((acc, p) => acc + Math.max(0.4, p.end_time - p.start_time), 0);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Detected Viral Moments</h1>
          <p className="page-subtitle">Pick parts from different moments, trim & reorder them, then merge into one viral clip</p>
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <button
            className="btn btn-primary"
            disabled={mergingBusy || filtered.length === 0}
            onClick={handleAutoSmartMashup}
            title="Auto-select top Hook + Highlights + Climax from different parts of the video"
          >
            <Wand2 size={14} /> AI Auto-Mashup Clip
          </button>
          <select className="select" style={{ width: 220 }} value={filterVideo} onChange={(e) => setFilterVideo(e.target.value)}>
            <option value="all">All Analyzed Videos</option>
            {videos.map((v) => (
              <option key={v.id} value={v.id}>{v.filename}</option>
            ))}
          </select>
          <select className="select" style={{ width: 150 }} value={minScore} onChange={(e) => setMinScore(Number(e.target.value))}>
            <option value={0}>All Scores</option>
            <option value={50}>Score 50+</option>
            <option value={70}>Score 70+</option>
            <option value={80}>Score 80+</option>
          </select>
        </div>
      </div>

      {/* Multi-Part Merge Builder (Inspect, Trim & Merge Selected Parts Before Cutting) */}
      {mergeParts.length > 0 && (
        <div className="card" style={{ marginBottom: 16, border: '1px solid var(--accent)', background: 'rgba(99, 102, 241, 0.08)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 10, flexWrap: 'wrap' }}>
            <div>
              <div style={{ fontWeight: 700, fontSize: 15, display: 'flex', alignItems: 'center', gap: 8 }}>
                <Layers size={16} color="var(--accent)" />
                Multi-Part Clip Builder ({mergeParts.length} parts • {totalMergeDur.toFixed(1)}s total)
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                Adjust start/end timestamps or reorder parts below before cutting & merging into one seamless clip.
              </div>
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                className="input"
                style={{ width: 240 }}
                placeholder="Merged clip title..."
                value={mergeTitle}
                onChange={(e) => setMergeTitle(e.target.value)}
              />
              <button className="btn btn-sm btn-primary" disabled={mergingBusy} onClick={() => handleMergeAndBuildClip(true)}>
                <Play size={13} /> {mergingBusy ? 'Merging...' : 'Merge & Edit in Studio'}
              </button>
              <button className="btn btn-sm" disabled={mergingBusy} onClick={() => handleMergeAndBuildClip(false)}>
                <Scissors size={13} /> Merge & Save Clip
              </button>
              <button className="btn btn-sm" onClick={() => setMergeParts([])} title="Clear Merge Queue">
                <X size={13} />
              </button>
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {mergeParts.map((part, idx) => (
              <div
                key={part.uid}
                style={{
                  display: 'grid',
                  gridTemplateColumns: '90px 1fr auto auto',
                  gap: 10,
                  alignItems: 'center',
                  padding: '8px 10px',
                  borderRadius: 8,
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <span className={`badge ${idx === 0 ? 'badge-warning' : 'badge-accent'}`}>
                  #{idx + 1} {idx === 0 ? 'HOOK' : part.role}
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 600, fontSize: 12.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {part.label}
                  </div>
                  {part.transcript && (
                    <div style={{ fontSize: 11, color: 'var(--text-secondary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                      "{part.transcript}"
                    </div>
                  )}
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 11.5 }}>
                  <label>In:</label>
                  <input
                    className="input"
                    type="number"
                    step="0.2"
                    min="0"
                    style={{ width: 76 }}
                    value={part.start_time}
                    onChange={(e) => {
                      const val = Math.max(0, Number(e.target.value));
                      setMergeParts((prev) => prev.map((x) => (x.uid === part.uid ? { ...x, start_time: val } : x)));
                    }}
                  />
                  <label>Out:</label>
                  <input
                    className="input"
                    type="number"
                    step="0.2"
                    min="0.5"
                    style={{ width: 76 }}
                    value={part.end_time}
                    onChange={(e) => {
                      const val = Math.max(part.start_time + 0.4, Number(e.target.value));
                      setMergeParts((prev) => prev.map((x) => (x.uid === part.uid ? { ...x, end_time: val } : x)));
                    }}
                  />
                  <span style={{ color: 'var(--text-muted)', minWidth: 42 }}>
                    ({Math.max(0.4, part.end_time - part.start_time).toFixed(1)}s)
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 4 }}>
                  <button
                    className="btn btn-sm"
                    disabled={idx === 0}
                    onClick={() =>
                      setMergeParts((prev) => {
                        const arr = [...prev];
                        [arr[idx - 1], arr[idx]] = [arr[idx], arr[idx - 1]];
                        return arr;
                      })
                    }
                    title="Move earlier"
                  >
                    <ArrowUp size={12} />
                  </button>
                  <button
                    className="btn btn-sm"
                    disabled={idx === mergeParts.length - 1}
                    onClick={() =>
                      setMergeParts((prev) => {
                        const arr = [...prev];
                        [arr[idx], arr[idx + 1]] = [arr[idx + 1], arr[idx]];
                        return arr;
                      })
                    }
                    title="Move later"
                  >
                    <ArrowDown size={12} />
                  </button>
                  <button
                    className="btn btn-sm btn-danger"
                    onClick={() => setMergeParts((prev) => prev.filter((x) => x.uid !== part.uid))}
                    title="Remove part"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 48 }}>
          <Sparkles size={32} color="var(--text-muted)" style={{ marginBottom: 8 }} />
          <div style={{ fontWeight: 600 }}>No detected moments yet</div>
          <p style={{ color: 'var(--text-secondary)', marginTop: 4, marginBottom: 14 }}>
            Run the AI Analyzer on an imported video to discover ranked moments.
          </p>
          <button className="btn btn-primary" onClick={() => setActiveNav('analyzer')}>Go to AI Analyzer</button>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {filtered.map((m) => (
            <div key={m.id} className="card" style={{ display: 'grid', gridTemplateColumns: '190px 1fr', gap: 16 }}>
              <div>
                <div style={{ height: 112, borderRadius: 8, overflow: 'hidden', background: '#05070b', position: 'relative', marginBottom: 8 }}>
                  <img
                    src={apiUrl(`/videos/${m.video_id}/thumbnail`)}
                    alt="Moment"
                    style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                    onError={(e) => ((e.target as HTMLImageElement).style.display = 'none')}
                  />
                  <span className="badge badge-success" style={{ position: 'absolute', top: 6, left: 6, background: 'rgba(0,0,0,0.82)' }}>
                    Score {Math.round(m.viral_score)}/100
                  </span>
                  <span className="badge" style={{ position: 'absolute', bottom: 6, right: 6, background: 'rgba(0,0,0,0.82)' }}>
                    {m.duration.toFixed(1)}s
                  </span>
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                  {m.start_time.toFixed(1)}s → {m.end_time.toFixed(1)}s
                </div>
              </div>

              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8, marginBottom: 6 }}>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 700 }}>{m.suggested_title || m.primary_category}</div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                      <span className="badge badge-accent">{m.primary_category.replace(/_/g, ' ')}</span>
                      {m.secondary_categories.map((sc) => (
                        <span key={sc} className="badge">{sc.replace(/_/g, ' ')}</span>
                      ))}
                      {(m.speaker_info as any)?.is_multi_part && (
                        <span className="badge badge-success">
                          Story Arc ({((m.speaker_info as any)?.story_parts || []).length} merged sections)
                        </span>
                      )}
                      {(m.speaker_info as any)?.context_check?.self_contained && (
                        <span className="badge badge-accent">Context Verified</span>
                      )}
                      {(m.speaker_info as any)?.narrative_arc?.duration_bracket && (
                        <span className="badge">{(m.speaker_info as any).narrative_arc.duration_bracket}</span>
                      )}
                      {m.suggested_hook && <span className="badge badge-warning">Hook: {m.suggested_hook}</span>}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      className="btn btn-sm"
                      title="Save to Favorites"
                      onClick={() => api.updateMoment(m.id, { is_favorite: !m.is_favorite }).then(() => refreshMoments())}
                    >
                      <Heart size={13} color={m.is_favorite ? '#ef4444' : undefined} fill={m.is_favorite ? '#ef4444' : 'none'} />
                    </button>
                    <button
                      className="btn btn-sm"
                      title="Good Clip Feedback"
                      onClick={() => api.submitFeedback(m.id, 'good_clip').then(() => showToast('success', 'Recorded positive feedback'))}
                    >
                      <ThumbsUp size={13} />
                    </button>
                    <button
                      className="btn btn-sm btn-danger"
                      title="Reject Moment"
                      onClick={() => api.submitFeedback(m.id, 'bad_clip').then(() => refreshMoments())}
                    >
                      <ThumbsDown size={13} />
                    </button>
                  </div>
                </div>

                <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginBottom: 6 }}>{m.context_summary}</p>
                {(m.speaker_info as any)?.narrative_arc?.payoff && (
                  <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginBottom: 6, padding: '5px 8px', borderRadius: 6, background: 'var(--bg-elevated)' }}>
                    <strong>Payoff:</strong> {(m.speaker_info as any).narrative_arc.payoff}
                  </div>
                )}
                {Array.isArray((m.speaker_info as any)?.story_parts) && ((m.speaker_info as any).story_parts.length > 1) && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
                    {((m.speaker_info as any).story_parts as Array<{ start_time: number; end_time: number; role?: string }>).map((sp, spi) => (
                      <span
                        key={spi}
                        style={{
                          fontSize: 11,
                          padding: '2px 7px',
                          borderRadius: 5,
                          background: 'rgba(99,102,241,0.14)',
                          border: '1px solid rgba(99,102,241,0.35)',
                          color: 'var(--text-primary)',
                        }}
                      >
                        {sp.role || `PART ${spi + 1}`}: {sp.start_time.toFixed(1)}s → {sp.end_time.toFixed(1)}s
                      </span>
                    ))}
                  </div>
                )}
                {m.transcript && (
                  <div style={{ fontSize: 12, background: 'var(--bg-elevated)', padding: '7px 10px', borderRadius: 6, marginBottom: 8, maxHeight: 56, overflow: 'hidden' }}>
                    "{m.transcript}"
                  </div>
                )}

                {editingMomentId === m.id && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 10, padding: 8, background: '#0c0f16', borderRadius: 7 }}>
                    <label style={{ fontSize: 11 }}>Start (s):</label>
                    <input className="input" style={{ width: 90 }} type="number" step="0.1" value={editStart} onChange={(e) => setEditStart(Number(e.target.value))} />
                    <label style={{ fontSize: 11 }}>End (s):</label>
                    <input className="input" style={{ width: 90 }} type="number" step="0.1" value={editEnd} onChange={(e) => setEditEnd(Number(e.target.value))} />
                    <label style={{ fontSize: 11 }}>Category:</label>
                    <input className="input" style={{ width: 160 }} value={editCat} onChange={(e) => setEditCat(e.target.value)} />
                    <button className="btn btn-sm btn-primary" onClick={() => handleSaveTimestamps(m)}><Check size={12} /> Save</button>
                    <button className="btn btn-sm" onClick={() => setEditingMomentId(null)}><X size={12} /></button>
                  </div>
                )}

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                  <button className="btn btn-sm btn-primary" disabled={busyId === m.id} onClick={() => handleGenerateClip(m, true)}>
                    <Play size={12} /> Edit in Clip Studio
                  </button>
                  <button
                    className="btn btn-sm"
                    style={{
                      borderColor: mergeParts.some((p) => p.moment_id === m.id) ? 'var(--accent)' : undefined,
                      background: mergeParts.some((p) => p.moment_id === m.id) ? 'rgba(99,102,241,0.18)' : undefined,
                    }}
                    onClick={() => handleAddPartToMerge(m)}
                  >
                    <Plus size={12} /> {mergeParts.some((p) => p.moment_id === m.id) ? 'Added to Merge' : 'Add Part to Merge'}
                  </button>
                  <button className="btn btn-sm" disabled={busyId === m.id} onClick={() => handleGenerateClip(m, false)}>
                    <Scissors size={12} /> Generate Clip
                  </button>
                  <button className="btn btn-sm" disabled={busyId === m.id} onClick={() => handleVariations(m)}>
                    <Layers size={12} /> Variations
                  </button>
                  <button className="btn btn-sm" onClick={() => setTitleStudioMoment(m)}>
                    <Sparkles size={12} /> Title Studio ({m.hook_suggestions?.length || 0})
                  </button>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      setEditingMomentId(m.id);
                      setEditStart(m.start_time);
                      setEditEnd(m.end_time);
                      setEditCat(m.primary_category);
                    }}
                  >
                    <Edit3 size={12} /> Edit Timestamps
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Title Studio Modal */}
      {titleStudioMoment && (
        <div
          style={{
            position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.72)', zIndex: 1000,
            display: 'grid', placeItems: 'center', padding: 24,
          }}
        >
          <div className="card" style={{ width: 680, maxHeight: '80vh', overflowY: 'auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
              <h3 style={{ fontSize: 16, fontWeight: 700 }}>AI Title & Hook Studio</h3>
              <div style={{ display: 'flex', gap: 8 }}>
                <button
                  className="btn btn-sm btn-primary"
                  onClick={async () => {
                    const res = await api.regenerateTitles(titleStudioMoment.id);
                    setTitleStudioMoment({ ...titleStudioMoment, hook_suggestions: res.options });
                    await refreshMoments();
                  }}
                >
                  Regenerate Options
                </button>
                <button className="btn btn-sm" onClick={() => setTitleStudioMoment(null)}><X size={14} /></button>
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(titleStudioMoment.hook_suggestions || []).map((opt, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: '9px 12px', borderRadius: 8, background: 'var(--bg-elevated)',
                    border: titleStudioMoment.suggested_title === opt.text ? '1px solid var(--accent)' : '1px solid var(--border-subtle)',
                    display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12,
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{opt.text}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 2 }}>
                      {opt.length_type} • {opt.style.replace(/_/g, ' ')}
                    </div>
                  </div>
                  <button className="btn btn-sm btn-primary" onClick={() => handleSelectTitle(titleStudioMoment, opt.text)}>
                    Select
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
