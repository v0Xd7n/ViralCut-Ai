import React, { useEffect, useRef, useState } from 'react';
import {
  Copy,
  Eye,
  EyeOff,
  Film,
  Lock,
  Music,
  Pause,
  Play,
  Redo2,
  Save,
  Scissors,
  SkipBack,
  SkipForward,
  Sparkles,
  Trash2,
  Undo2,
  Unlock,
  Volume2,
  VolumeX,
  Wand2,
} from 'lucide-react';
import { api, apiUrl } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';
import type { EditingProject, MediaAsset } from '../types';

const RATIOS = ['9:16', '1:1', '4:5', '4:3', '16:9', '3:4'];
const EDIT_STYLES = ['clean', 'normal', 'aggressive', 'cinematic'];
const BG_MODES = [
  { id: 'blurred_video', label: 'Blurred Duplicate Video' },
  { id: 'sharp_video', label: 'Sharp Duplicate Video' },
  { id: 'solid_black', label: 'Solid Black' },
  { id: 'solid_white', label: 'Solid White' },
  { id: 'gradient', label: 'Studio Gradient' },
];

export const ClipEditorPage: React.FC = () => {
  const {
    clips,
    editingProjects,
    activeEditingProject,
    setActiveEditingProject,
    presets,
    refreshClips,
    setActiveNav,
    showToast,
  } = useStudioStore();

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const videoPane2Ref = useRef<HTMLVideoElement | null>(null);
  const videoPane3Ref = useRef<HTMLVideoElement | null>(null);
  const [ep, setEp] = useState<EditingProject | null>(activeEditingProject || editingProjects[0] || null);
  const [historyPast, setHistoryPast] = useState<EditingProject[]>([]);
  const [historyFuture, setHistoryFuture] = useState<EditingProject[]>([]);
  const [inspectorTab, setInspectorTab] = useState<'framing' | 'captions' | 'audio' | 'background' | 'effects'>('framing');
  const [leftTab, setLeftTab] = useState<'clips' | 'music' | 'memes' | 'presets'>('clips');
  const [musicAssets, setMusicAssets] = useState<MediaAsset[]>([]);
  const [memeAssets, setMemeAssets] = useState<MediaAsset[]>([]);
  const [suggestedMemes, setSuggestedMemes] = useState<any[]>([]);
  const [waveform, setWaveform] = useState<number[]>([]);
  const [liveCaptionChunks, setLiveCaptionChunks] = useState<Array<{ start: number; end: number; words: Array<{ word: string; start: number; end: number }> }>>([]);
  const [muteIntervals, setMuteIntervals] = useState<Array<{ start: number; end: number }>>([]);
  const [layoutPreview, setLayoutPreview] = useState<any>({ layout: 'single' });
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [showSafeZones, setShowSafeZones] = useState(true);
  const [timelineZoom, setTimelineZoom] = useState(1);
  const [renderingPreview, setRenderingPreview] = useState(false);
  const [quickExporting, setQuickExporting] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [draggingCam, setDraggingCam] = useState<{
    startX: number;
    startY: number;
    origCx: number;
    origCy: number;
    paneW: number;
    paneH: number;
    boxW: number;
    boxH: number;
  } | null>(null);
  const [liveDragCenter, setLiveDragCenter] = useState<{ cx: number; cy: number } | null>(null);

  useEffect(() => {
    if (activeEditingProject && activeEditingProject.id !== ep?.id) {
      setEp(activeEditingProject);
      setPreviewUrl(null);
    }
  }, [activeEditingProject]);

  useEffect(() => {
    api.listAssets('music').then(setMusicAssets).catch(() => {});
    api.listAssets('meme').then(setMemeAssets).catch(() => {});
  }, []);

  const currentClip = clips.find((c) => c.id === ep?.clip_id) || null;

  useEffect(() => {
    if (!currentClip?.video_id) return;
    api.getWaveform(currentClip.video_id, 120).then((r) => setWaveform(r.peaks || [])).catch(() => {});
  }, [currentClip?.video_id]);

  // Fetch word-by-word captions (masked & with profanity mute intervals) for live preview
  useEffect(() => {
    if (!ep?.id) return;
    const censor = ep?.edit_configuration?.audio?.censor_profanity !== false;
    const customCsv = (ep?.edit_configuration?.audio?.custom_profanity_words || []).join(',');
    api.getEditingProjectCaptions(ep.id, censor, customCsv)
      .then((res) => {
        setLiveCaptionChunks(res.chunks || []);
        setMuteIntervals(res.mute_intervals || []);
      })
      .catch(() => {
        setLiveCaptionChunks([]);
        setMuteIntervals([]);
      });
  }, [
    ep?.id,
    ep?.edit_configuration?.captions?.preset_id,
    ep?.edit_configuration?.audio?.censor_profanity,
    (ep?.edit_configuration?.audio?.custom_profanity_words || []).join(','),
  ]);

  // Fetch tracked crop boxes for smart_crop, gaming_split, and podcast_split live preview
  useEffect(() => {
    const fm = ep?.edit_configuration?.framing_mode || 'smart_crop';
    const ar = ep?.edit_configuration?.aspect_ratio || '9:16';
    const fp = ep?.edit_configuration?.facecam_preset || 'auto';
    const fCustom = ep?.edit_configuration?.facecam_custom;
    const fSplit = ep?.edit_configuration?.facecam_split_pct;
    if (!ep?.id || (fm !== 'smart_crop' && fm !== 'gaming_split' && fm !== 'podcast_split')) {
      setLayoutPreview({ layout: 'single' });
      return;
    }
    api.getLayoutPreview(ep.id, fm, ar, fp, {
      cx: fCustom?.cx,
      cy: fCustom?.cy,
      zoom: fCustom?.zoom,
      splitPct: fSplit,
    })
      .then(setLayoutPreview)
      .catch(() => setLayoutPreview({ layout: 'single' }));
  }, [
    ep?.id,
    ep?.edit_configuration?.framing_mode,
    ep?.edit_configuration?.aspect_ratio,
    ep?.edit_configuration?.facecam_preset,
    ep?.edit_configuration?.facecam_custom?.cx,
    ep?.edit_configuration?.facecam_custom?.cy,
    ep?.edit_configuration?.facecam_custom?.zoom,
    ep?.edit_configuration?.facecam_split_pct,
  ]);

  // Autosave every 15s when editing project is open
  useEffect(() => {
    if (!ep) return;
    const timer = setInterval(() => {
      api.updateEditingProject(ep.id, {
        edit_configuration: ep.edit_configuration,
        timeline_configuration: ep.timeline_configuration,
        is_autosave: true,
      }).catch(() => {});
    }, 15000);
    return () => clearInterval(timer);
  }, [ep]);

  const mutateEp = (updater: (draft: EditingProject) => EditingProject) => {
    if (!ep) return;
    setPreviewUrl(null);
    setHistoryPast((prev) => [...prev.slice(-25), ep]);
    setHistoryFuture([]);
    const next = updater(structuredClone(ep));
    setEp(next);
    setActiveEditingProject(next);
  };

  const handleUndo = () => {
    if (!historyPast.length || !ep) return;
    const prev = historyPast[historyPast.length - 1];
    setHistoryPast((p) => p.slice(0, -1));
    setHistoryFuture((f) => [ep, ...f]);
    setEp(prev);
    setActiveEditingProject(prev);
  };

  const handleRedo = () => {
    if (!historyFuture.length || !ep) return;
    const next = historyFuture[0];
    setHistoryFuture((f) => f.slice(1));
    setHistoryPast((p) => [...p, ep]);
    setEp(next);
    setActiveEditingProject(next);
  };

  const handleSave = async () => {
    if (!ep) return;
    const saved = await api.updateEditingProject(ep.id, {
      title: ep.title,
      edit_configuration: ep.edit_configuration,
      timeline_configuration: ep.timeline_configuration,
      is_autosave: false,
    });
    setEp(saved);
    setActiveEditingProject(saved);
    await refreshClips();
    showToast('success', `Saved "${saved.title}" (v${saved.version})`);
  };

  const handleRenderPreview = async () => {
    if (!ep) return;
    setRenderingPreview(true);
    try {
      await handleSave();
      const res = await api.renderPreview(ep.id);
      setPreviewUrl(apiUrl(res.stream_url.replace('/api/v1', '')) + `?t=${Date.now()}`);
      showToast('success', 'Rendered composite preview with captions, title & audio ducking!');
    } catch (err: any) {
      showToast('error', err.message);
    } finally {
      setRenderingPreview(false);
    }
  };

  const handleOpenClip = async (clipId: string) => {
    const existing = editingProjects.find((p) => p.clip_id === clipId);
    if (existing) {
      setEp(existing);
      setActiveEditingProject(existing);
      setPreviewUrl(null);
      return;
    }
    const created = await api.createEditingProject({ clip_id: clipId });
    await refreshClips();
    setEp(created);
    setActiveEditingProject(created);
    setPreviewUrl(null);
  };

  const handleSplitAtPlayhead = () => {
    if (!ep || currentTime <= 0.2) return;
    mutateEp((draft) => {
      const tracks = draft.timeline_configuration?.tracks || [];
      const vTrack = tracks[0];
      if (!vTrack?.items?.length) return draft;
      const targetIdx = vTrack.items.findIndex((it: any) => currentTime > it.start + 0.1 && currentTime < it.end - 0.1);
      if (targetIdx === -1) return draft;
      const item = vTrack.items[targetIdx];
      const left = { ...item, end: Number(currentTime.toFixed(2)) };
      const right = { ...item, id: `${item.id}_s${Date.now()}`, start: Number(currentTime.toFixed(2)) };
      vTrack.items.splice(targetIdx, 1, left, right);
      return draft;
    });
    showToast('info', `Split timeline at ${currentTime.toFixed(2)}s`);
  };

  const syncSlavePanes = (t: number, shouldPlay?: boolean) => {
    [videoPane2Ref.current, videoPane3Ref.current].forEach((p) => {
      if (!p) return;
      if (Math.abs(p.currentTime - t) > 0.12) p.currentTime = t;
      if (shouldPlay === true && p.paused) p.play().catch(() => {});
      if (shouldPlay === false && !p.paused) p.pause();
    });
  };

  const handleVideoTimeUpdate = (el: HTMLVideoElement) => {
    const t = el.currentTime;
    setCurrentTime(t);
    syncSlavePanes(t);
    const censor = ep?.edit_configuration?.audio?.censor_profanity !== false;
    const shouldMute = censor && muteIntervals.some((iv) => t >= iv.start && t <= iv.end);
    if (el.muted !== shouldMute) {
      el.muted = shouldMute;
    }
  };

  const togglePlay = () => {
    const el = videoRef.current;
    if (!el) return;
    if (el.paused) {
      el.play();
      syncSlavePanes(el.currentTime, true);
      setPlaying(true);
    } else {
      el.pause();
      syncSlavePanes(el.currentTime, false);
      setPlaying(false);
    }
  };

  const stepFrame = (dir: number) => {
    const el = videoRef.current;
    if (!el) return;
    el.pause();
    setPlaying(false);
    const nextT = Math.max(0, el.currentTime + dir * (1 / 30));
    el.currentTime = nextT;
    syncSlavePanes(nextT, false);
  };

  if (!ep || !currentClip) {
    return (
      <div style={{ padding: 36 }}>
        <div className="card" style={{ textAlign: 'center', padding: 48, maxWidth: 560, margin: '40px auto' }}>
          <Film size={36} color="#818cf8" style={{ marginBottom: 10 }} />
          <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 6 }}>No Clip Loaded in Editor</h2>
          <p style={{ color: 'var(--text-secondary)', marginBottom: 18 }}>
            Generate a clip from Detected Moments, or import an existing clip directly from the Import Center.
          </p>
          {clips.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 14 }}>
              {clips.slice(0, 5).map((c) => (
                <button key={c.id} className="btn btn-primary" onClick={() => handleOpenClip(c.id)}>
                  Open Clip: {c.name} ({c.duration.toFixed(1)}s)
                </button>
              ))}
            </div>
          ) : (
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
              <button className="btn btn-primary" onClick={() => setActiveNav('moments')}>Detected Moments</button>
              <button className="btn" onClick={() => setActiveNav('import')}>Import Pre-Cut Clip</button>
            </div>
          )}
        </div>
      </div>
    );
  }

  const cfg = ep.edit_configuration || {};
  const capCfg = cfg.captions || {};
  const audioCfg = cfg.audio || {};
  const bgCfg = cfg.background || {};
  const fxCfg = cfg.effects || {};
  const ratio = cfg.aspect_ratio || '9:16';

  const aeColorGrade = String(fxCfg.color_grade || 'none');
  const aeGlow = Number(fxCfg.glow || 0);
  const aeClarity = Number(fxCfg.clarity ?? (fxCfg.sharpen ? 0.55 : 0));
  const aeChromatic = Number(fxCfg.chromatic_aberration || 0);
  const aeGrain = Number(fxCfg.film_grain || 0);
  const aeMotion = String(fxCfg.camera_motion || 'none');
  const previewVideoFilter = (() => {
    const b = 1 + Number(fxCfg.brightness || 0) + (aeGlow > 0.05 ? aeGlow * 0.06 : 0);
    let c = Number(fxCfg.contrast || 1) * (1 + aeClarity * 0.14);
    let s = fxCfg.black_and_white ? 0 : Number(fxCfg.saturation || 1);
    let sep = 0;
    let hue = 0;
    if (!fxCfg.black_and_white) {
      if (aeColorGrade === 'teal_orange') { c *= 1.08; s *= 1.15; }
      else if (aeColorGrade === 'moody_dark') { c *= 1.12; s *= 0.86; }
      else if (aeColorGrade === 'warm_luxury') { c *= 1.05; s *= 1.08; sep = 0.12; }
      else if (aeColorGrade === 'vibrant_pop') { c *= 1.1; s *= 1.24; }
      else if (aeColorGrade === 'cyber_neon') { c *= 1.14; s *= 1.28; hue = -8; }
      else if (aeColorGrade === 'vintage_film') { c *= 0.94; s *= 0.82; sep = 0.22; }
    }
    const parts = [
      `brightness(${b.toFixed(2)})`,
      `contrast(${c.toFixed(2)})`,
      `saturate(${s.toFixed(2)})`,
    ];
    if (sep > 0) parts.push(`sepia(${sep.toFixed(2)})`);
    if (hue !== 0) parts.push(`hue-rotate(${hue}deg)`);
    if (aeGlow > 0.05) parts.push(`drop-shadow(0 0 ${Math.round(aeGlow * 14)}px rgba(255,255,255,${(aeGlow * 0.35).toFixed(2)}))`);
    return parts.join(' ');
  })();

  const previewMotionTransform = (() => {
    const dur = Math.max(1, currentClip.duration || 10);
    if (aeMotion === 'slow_zoom_in') {
      const sc = 1 + 0.12 * Math.min(1, currentTime / dur);
      return `scale(${sc.toFixed(4)})`;
    }
    if (aeMotion === 'zoom_pulse') {
      const sc = 1 + 0.045 * (0.5 + 0.5 * Math.sin((2 * Math.PI * currentTime) / 0.85));
      return `scale(${sc.toFixed(4)})`;
    }
    if (aeMotion === 'handheld_drift') {
      const tx = 1.6 * Math.sin(currentTime * 1.8);
      const ty = 1.6 * Math.cos(currentTime * 1.3);
      return `scale(1.08) translate(${tx.toFixed(2)}%, ${ty.toFixed(2)}%)`;
    }
    return 'none';
  })();
  const activePreset = (presets?.caption_presets || {})[capCfg.preset_id || 'yellow_highlighted'] || {};
  const effectiveAnimation = capCfg.animation || activePreset.animation || 'pop';
  const effectiveAnimSpeed = Number(capCfg.animation_speed ?? activePreset.animation_speed ?? 1.0);
  const effectiveUppercase = capCfg.uppercase ?? activePreset.uppercase ?? false;
  const effectiveMaxWords = Math.max(1, Number(capCfg.max_words_per_line ?? activePreset.max_words_per_line ?? 4));
  const effectiveMaxChars = Math.max(8, Number(capCfg.max_chars_per_line ?? activePreset.max_chars_per_line ?? 24));
  const rawFontFamily = capCfg.font_family || activePreset.font_family || 'Impact';
  const effectiveFontFamily = rawFontFamily === 'Inter Black' ? 'Arial Black' : rawFontFamily;
  const effectiveFontSize = Number(capCfg.font_size ?? activePreset.font_size ?? 54);
  const effectiveFontWeight = Number(capCfg.font_weight ?? activePreset.font_weight ?? 800);
  const effectiveTextColor = capCfg.text_color || activePreset.text_color || '#FFFFFF';
  const effectiveHighlight = capCfg.highlight_color || activePreset.highlight_color || '#FFE600';
  const effectiveOutlineColor = capCfg.outline_color || activePreset.outline_color || '#000000';
  const effectiveStrokeWidth = Math.max(0, Number(capCfg.stroke_width ?? activePreset.stroke_width ?? 3));
  const effectiveBgBox = capCfg.background_box ?? activePreset.background_box ?? false;
  const effectiveBgColor = capCfg.background_color || activePreset.background_color || '#09090B';
  const effectiveBgOpacity = Number(capCfg.background_opacity ?? activePreset.background_opacity ?? 0.68);
  const effectivePos = capCfg.position || activePreset.position || 'lower_middle';

  const hexWithAlpha = (hex: string, alpha: number) => {
    const clean = hex.replace('#', '');
    if (clean.length !== 6) return `rgba(9,9,11,${alpha})`;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${Math.max(0, Math.min(1, alpha))})`;
  };

  const previewCaptionChunks = (() => {
    const allWords = liveCaptionChunks.flatMap((c) => c.words || []);
    if (!allWords.length) return liveCaptionChunks;
    const out: typeof liveCaptionChunks = [];
    let cur: typeof allWords = [];
    let curChars = 0;
    for (const w of allWords) {
      const nextChars = curChars + (cur.length ? 1 : 0) + w.word.length;
      if (cur.length && (cur.length >= effectiveMaxWords || nextChars > effectiveMaxChars || w.start - cur[cur.length - 1].end > 0.65)) {
        out.push({ start: cur[0].start, end: cur[cur.length - 1].end, words: cur });
        cur = [];
        curChars = 0;
      }
      cur.push(w);
      curChars += (cur.length > 1 ? 1 : 0) + w.word.length;
    }
    if (cur.length) out.push({ start: cur[0].start, end: cur[cur.length - 1].end, words: cur });
    return out;
  })();
  const activeChunk = previewCaptionChunks.find((c) => currentTime >= c.start && currentTime <= c.end + 0.12) || null;
  const activeLayout =
    (layoutPreview?.segments || []).find((s: any) => currentTime >= s.start && currentTime <= s.end) || layoutPreview;

  const handleGoToExport = async () => {
    await handleSave();
    setActiveNav('export');
  };

  const handleQuickExport = async () => {
    if (!ep) return;
    setQuickExporting(true);
    try {
      const saved = await api.updateEditingProject(ep.id, {
        title: ep.title,
        edit_configuration: { ...ep.edit_configuration, title: { ...(ep.edit_configuration?.title || {}), enabled: false } },
        timeline_configuration: ep.timeline_configuration,
        is_autosave: false,
      });
      await api.enqueueExports([
        {
          editing_project_id: saved.id,
          aspect_ratio: ratio,
          resolution: '1080p',
          format: 'mp4',
          codec: 'h264',
          fps: 30,
          video_bitrate: '8M',
          audio_normalize: true,
          filename_template: '{title}_{ratio}_{index}',
        },
      ]);
      showToast('success', 'Export started! Opening Export Center...');
      setActiveNav('export');
    } catch (err: any) {
      showToast('error', err.message || 'Export failed to start');
    } finally {
      setQuickExporting(false);
    }
  };

  const aspectBoxStyle = (): React.CSSProperties => {
    const map: Record<string, string> = {
      '9:16': '9 / 16',
      '1:1': '1 / 1',
      '4:5': '4 / 5',
      '4:3': '4 / 3',
      '16:9': '16 / 9',
      '3:4': '3 / 4',
    };
    return {
      aspectRatio: map[ratio] || '9 / 16',
      height: ratio === '16:9' || ratio === '4:3' ? 'auto' : '100%',
      width: ratio === '16:9' || ratio === '4:3' ? '100%' : 'auto',
      maxHeight: '100%',
      maxWidth: '100%',
      position: 'relative',
      containerType: 'inline-size',
      background: '#000',
      borderRadius: 10,
      overflow: 'hidden',
      border: '1px solid #2b344a',
    };
  };

  const tracks = ep.timeline_configuration?.tracks || [];
  const totalDur = Math.max(1, currentClip.duration);

  return (
    <div className="editor-workspace">
      {/* LEFT PANEL: Assets & Presets */}
      <div className="editor-left">
        <div style={{ display: 'flex', gap: 4, marginBottom: 10 }}>
          {(['clips', 'music', 'memes', 'presets'] as const).map((t) => (
            <button key={t} className={`btn btn-sm ${leftTab === t ? 'btn-primary' : ''}`} style={{ flex: 1, padding: '4px 6px' }} onClick={() => setLeftTab(t)}>
              {t.charAt(0).toUpperCase() + t.slice(1)}
            </button>
          ))}
        </div>

        {leftTab === 'clips' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {clips.map((c) => (
              <div
                key={c.id}
                onClick={() => handleOpenClip(c.id)}
                style={{
                  padding: 8, borderRadius: 7, cursor: 'pointer',
                  background: c.id === currentClip.id ? 'rgba(99,102,241,0.18)' : 'var(--bg-elevated)',
                  border: `1px solid ${c.id === currentClip.id ? 'var(--accent)' : 'var(--border-subtle)'}`,
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 12 }}>{c.name}</div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{c.duration.toFixed(1)}s • {c.variation_type}</div>
              </div>
            ))}
          </div>
        )}

        {leftTab === 'music' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {musicAssets.map((m) => {
              const selected = audioCfg.music_asset_id === m.id;
              return (
                <div key={m.id} style={{ padding: 8, background: 'var(--bg-elevated)', borderRadius: 7, border: `1px solid ${selected ? 'var(--accent)' : 'var(--border-subtle)'}` }}>
                  <div style={{ fontWeight: 600, fontSize: 12 }}>{m.name}</div>
                  <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginBottom: 6 }}>{m.mood} • {m.bpm || '—'} BPM</div>
                  <button
                    className={`btn btn-sm ${selected ? 'btn-primary' : ''}`}
                    onClick={() =>
                      mutateEp((d) => {
                        d.edit_configuration.audio = { ...d.edit_configuration.audio, music_asset_id: m.id };
                        return d;
                      })
                    }
                  >
                    <Music size={11} /> {selected ? 'Active Track' : 'Use Track'}
                  </button>
                </div>
              );
            })}
          </div>
        )}

        {leftTab === 'memes' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <button
              className="btn btn-sm btn-primary"
              onClick={async () => {
                const res = await api.suggestMemes(ep.id);
                setSuggestedMemes(res.suggestions);
                showToast('info', `Found ${res.suggestions.length} context meme suggestion(s) — approve to add`);
              }}
            >
              <Sparkles size={12} /> AI Suggest Memes
            </button>

            {suggestedMemes.map((sug) => (
              <div key={sug.id} style={{ padding: 8, background: 'rgba(245,158,11,0.1)', border: '1px solid rgba(245,158,11,0.35)', borderRadius: 7 }}>
                <div style={{ fontWeight: 600, fontSize: 12 }}>{sug.asset_name} @ {sug.timestamp}s</div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginBottom: 6 }}>{sug.reason}</div>
                <button
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    mutateEp((d) => {
                      const cur = d.edit_configuration.memes || [];
                      d.edit_configuration.memes = [...cur, { ...sug, approved: true }];
                      d.timeline_configuration.tracks[5].items.push({
                        id: sug.id, label: sug.asset_name, start: sug.timestamp, end: sug.timestamp + sug.duration,
                      });
                      return d;
                    });
                    setSuggestedMemes((prev) => prev.filter((x) => x.id !== sug.id));
                  }}
                >
                  Approve & Insert
                </button>
              </div>
            ))}

            {memeAssets.map((ma) => (
              <div key={ma.id} style={{ padding: 8, background: 'var(--bg-elevated)', borderRadius: 7 }}>
                <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 4 }}>{ma.name}</div>
                <button
                  className="btn btn-sm"
                  onClick={() =>
                    mutateEp((d) => {
                      const cur = d.edit_configuration.memes || [];
                      const ts = Number(currentTime.toFixed(2));
                      const item = {
                        id: `m_${Date.now()}`, asset_id: ma.id, asset_name: ma.name, asset_path: ma.file_path,
                        timestamp: ts, duration: 1.5, scale: 0.28, x: 0.72, y: 0.24, opacity: 0.95, approved: true,
                      };
                      d.edit_configuration.memes = [...cur, item];
                      d.timeline_configuration.tracks[5].items.push({ id: item.id, label: ma.name, start: ts, end: ts + 1.5 });
                      return d;
                    })
                  }
                >
                  + Insert @ Playhead
                </button>
              </div>
            ))}
          </div>
        )}

        {leftTab === 'presets' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {EDIT_STYLES.map((st) => (
              <button
                key={st}
                className={`btn ${cfg.editing_style === st ? 'btn-primary' : ''}`}
                onClick={async () => {
                  const updated = await api.applyPreset(ep.id, st);
                  setEp(updated);
                  setActiveEditingProject(updated);
                  showToast('success', `Applied ${st.toUpperCase()} editing preset`);
                }}
              >
                <Wand2 size={13} /> Style: {st.toUpperCase()}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* CENTER PANEL: Aspect Ratio Canvas Preview + Controls */}
      <div className="editor-center">
        <div style={{ display: 'flex', width: '100%', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <span style={{ fontWeight: 700 }}>{ep.title}</span>
            <span className="badge badge-accent">{ratio}</span>
            <span className="badge">{cfg.editing_style || 'normal'}</span>
          </div>
          <div style={{ display: 'flex', gap: 6 }}>
            <button className="btn btn-sm" onClick={() => setShowSafeZones(!showSafeZones)}>
              {showSafeZones ? 'Hide Safe Zones' : 'Show Safe Zones'}
            </button>
            <button className="btn btn-sm" onClick={handleRenderPreview} disabled={renderingPreview}>
              <Sparkles size={12} /> {renderingPreview ? 'Rendering...' : 'Render Composite Preview'}
            </button>
            <button className="btn btn-sm btn-primary" onClick={handleSave}>
              <Save size={12} /> Save
            </button>
          </div>
        </div>

        {/* Aspect-Ratio Video Preview Stage */}
        <div style={{ flex: 1, width: '100%', display: 'grid', placeItems: 'center', overflow: 'hidden', padding: 6 }}>
          <div style={aspectBoxStyle()}>
            <div style={{ width: '100%', height: '100%', transform: previewMotionTransform, transformOrigin: 'center center' }}>
            {!previewUrl &&
            ((cfg.framing_mode || 'smart_crop') === 'smart_crop' ||
              cfg.framing_mode === 'gaming_split' ||
              cfg.framing_mode === 'podcast_split') &&
            activeLayout?.top ? (() => {
              const splitPct = Math.max(20, Math.min(60, Number(cfg.facecam_split_pct ?? layoutPreview?.top_pct ?? 33)));
              const isGaming = activeLayout.layout === 'gaming_split';
              const topBox = { ...activeLayout.top };
              if (isGaming && liveDragCenter) {
                topBox.x = Math.max(0, Math.min(1 - topBox.w, liveDragCenter.cx - topBox.w * 0.5));
                topBox.y = Math.max(0, Math.min(1 - topBox.h, liveDragCenter.cy - topBox.h * 0.5));
              }
              return (
              <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: '#000' }}>
                {/* PRIMARY PANE: 100% height when 1-person / smart_crop shot, customizable splitPct% for gaming_split, 50% for 2/3-person podcast */}
                <div
                  style={{
                    position: 'relative',
                    width: '100%',
                    height:
                      activeLayout.layout === 'single'
                        ? '100%'
                        : isGaming
                        ? `${splitPct}%`
                        : '50%',
                    overflow: 'hidden',
                    cursor: isGaming ? (draggingCam ? 'grabbing' : 'grab') : 'default',
                    userSelect: 'none',
                    borderBottom: activeLayout.layout === 'single' ? 'none' : '1px solid rgba(255,255,255,0.16)',
                  }}
                  onPointerDown={isGaming ? (e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
                    const curCx = Number(cfg.facecam_custom?.cx ?? layoutPreview?.facecam_cx ?? (topBox.x + topBox.w * 0.5));
                    const curCy = Number(cfg.facecam_custom?.cy ?? layoutPreview?.facecam_cy ?? (topBox.y + topBox.h * 0.5));
                    setDraggingCam({
                      startX: e.clientX,
                      startY: e.clientY,
                      origCx: curCx,
                      origCy: curCy,
                      paneW: Math.max(40, rect.width),
                      paneH: Math.max(40, rect.height),
                      boxW: topBox.w,
                      boxH: topBox.h,
                    });
                    setLiveDragCenter({ cx: curCx, cy: curCy });
                  } : undefined}
                  onPointerMove={isGaming && draggingCam ? (e) => {
                    const dx = (e.clientX - draggingCam.startX) / draggingCam.paneW;
                    const dy = (e.clientY - draggingCam.startY) / draggingCam.paneH;
                    const nextCx = Math.max(0.05, Math.min(0.95, Number((draggingCam.origCx - dx * draggingCam.boxW).toFixed(4))));
                    const nextCy = Math.max(0.05, Math.min(0.95, Number((draggingCam.origCy - dy * draggingCam.boxH).toFixed(4))));
                    setLiveDragCenter({ cx: nextCx, cy: nextCy });
                  } : undefined}
                  onPointerUp={isGaming && draggingCam ? (e) => {
                    const dx = (e.clientX - draggingCam.startX) / draggingCam.paneW;
                    const dy = (e.clientY - draggingCam.startY) / draggingCam.paneH;
                    const nextCx = Math.max(0.05, Math.min(0.95, Number((draggingCam.origCx - dx * draggingCam.boxW).toFixed(4))));
                    const nextCy = Math.max(0.05, Math.min(0.95, Number((draggingCam.origCy - dy * draggingCam.boxH).toFixed(4))));
                    const curZoom = Number(cfg.facecam_custom?.zoom ?? layoutPreview?.facecam_zoom ?? 1.0);
                    setDraggingCam(null);
                    setLiveDragCenter(null);
                    mutateEp((d) => ({
                      ...d,
                      edit_configuration: {
                        ...d.edit_configuration,
                        facecam_preset: 'custom',
                        facecam_custom: { cx: nextCx, cy: nextCy, zoom: curZoom },
                      },
                    }));
                  } : undefined}
                  onWheel={isGaming ? (e) => {
                    e.preventDefault();
                    const curZoom = Number(cfg.facecam_custom?.zoom ?? layoutPreview?.facecam_zoom ?? 1.0);
                    const nextZoom = Math.max(0.6, Math.min(3.0, Number((curZoom + (e.deltaY < 0 ? 0.12 : -0.12)).toFixed(2))));
                    const curCx = Number(cfg.facecam_custom?.cx ?? layoutPreview?.facecam_cx ?? (topBox.x + topBox.w * 0.5));
                    const curCy = Number(cfg.facecam_custom?.cy ?? layoutPreview?.facecam_cy ?? (topBox.y + topBox.h * 0.5));
                    mutateEp((d) => ({
                      ...d,
                      edit_configuration: {
                        ...d.edit_configuration,
                        facecam_preset: 'custom',
                        facecam_custom: { cx: curCx, cy: curCy, zoom: nextZoom },
                      },
                    }));
                  } : undefined}
                >
                  <video
                    ref={videoRef}
                    key={`primary-${currentClip.id}`}
                    src={apiUrl(`/clips/${currentClip.id}/stream`)}
                    onTimeUpdate={(e) => handleVideoTimeUpdate(e.target as HTMLVideoElement)}
                    onEnded={() => {
                      setPlaying(false);
                      syncSlavePanes(0, false);
                    }}
                    style={{
                      position: 'absolute',
                      width: `${(1 / Math.max(0.08, topBox.w)) * 100}%`,
                      height: `${(1 / Math.max(0.08, topBox.h)) * 100}%`,
                      left: `${-(topBox.x / Math.max(0.08, topBox.w)) * 100}%`,
                      top: `${-(topBox.y / Math.max(0.08, topBox.h)) * 100}%`,
                      maxWidth: 'none',
                      pointerEvents: 'none',
                      transition: draggingCam ? 'none' : 'left 0.16s ease-out, top 0.16s ease-out, width 0.16s ease-out, height 0.16s ease-out',
                      filter: previewVideoFilter,
                    }}
                  />
                  {isGaming && (
                    <div
                      style={{
                        position: 'absolute',
                        top: 6,
                        left: 6,
                        fontSize: 10,
                        padding: '2px 7px',
                        borderRadius: 99,
                        background: 'rgba(0,0,0,0.68)',
                        color: '#e2e8f0',
                        pointerEvents: 'none',
                      }}
                    >
                      Drag face • Scroll zoom ({Number(cfg.facecam_custom?.zoom ?? layoutPreview?.facecam_zoom ?? 1).toFixed(2)}x)
                    </div>
                  )}
                </div>

                {/* SECONDARY PANE(S): Hidden automatically when only 1 person is on frame */}
                {activeLayout.layout === 'podcast_3' && activeLayout.bottom_left && activeLayout.bottom_right ? (
                  <div style={{ display: 'flex', width: '100%', height: '50%' }}>
                    {[
                      { ref: videoPane2Ref, box: activeLayout.bottom_left, k: 'bl' },
                      { ref: videoPane3Ref, box: activeLayout.bottom_right, k: 'br' },
                    ].map((pane) => (
                      <div key={pane.k} style={{ position: 'relative', width: '50%', height: '100%', overflow: 'hidden' }}>
                        <video
                          ref={pane.ref}
                          muted
                          key={`${pane.k}-${currentClip.id}`}
                          src={apiUrl(`/clips/${currentClip.id}/stream`)}
                          style={{
                            position: 'absolute',
                            width: `${(1 / Math.max(0.08, pane.box.w)) * 100}%`,
                            height: `${(1 / Math.max(0.08, pane.box.h)) * 100}%`,
                            left: `${-(pane.box.x / Math.max(0.08, pane.box.w)) * 100}%`,
                            top: `${-(pane.box.y / Math.max(0.08, pane.box.h)) * 100}%`,
                            maxWidth: 'none',
                            filter: previewVideoFilter,
                          }}
                        />
                      </div>
                    ))}
                  </div>
                ) : activeLayout.layout !== 'single' && activeLayout.bottom ? (
                  <div
                    style={{
                      position: 'relative',
                      width: '100%',
                      height: isGaming ? `${100 - splitPct}%` : '50%',
                      overflow: 'hidden',
                      background: '#000',
                    }}
                  >
                    <video
                      ref={videoPane2Ref}
                      muted
                      key={`bot-${currentClip.id}`}
                      src={apiUrl(`/clips/${currentClip.id}/stream`)}
                      style={{
                        position: 'absolute',
                        width: `${(1 / Math.max(0.08, activeLayout.bottom.w)) * 100}%`,
                        height: `${(1 / Math.max(0.08, activeLayout.bottom.h)) * 100}%`,
                        left: `${-(activeLayout.bottom.x / Math.max(0.08, activeLayout.bottom.w)) * 100}%`,
                        top: `${-(activeLayout.bottom.y / Math.max(0.08, activeLayout.bottom.h)) * 100}%`,
                        maxWidth: 'none',
                        filter: previewVideoFilter,
                      }}
                    />
                  </div>
                ) : null}
              </div>
              );
            })() : (
              <video
                ref={videoRef}
                key={previewUrl || currentClip.id}
                src={previewUrl || apiUrl(`/clips/${currentClip.id}/stream`)}
                onTimeUpdate={(e) => handleVideoTimeUpdate(e.target as HTMLVideoElement)}
                onEnded={() => setPlaying(false)}
                style={{
                  width: '100%',
                  height: '100%',
                  objectFit: cfg.framing_mode === 'fit' ? 'contain' : 'cover',
                  filter: previewVideoFilter,
                }}
              />
            )}
            </div>

            {/* Live AE Overlays (Letterbox matte, Vignette, Color/Glow atmosphere) */}
            {!fxCfg.black_and_white && aeColorGrade !== 'none' && (
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  pointerEvents: 'none',
                  mixBlendMode: 'soft-light',
                  background:
                    aeColorGrade === 'teal_orange'
                      ? 'linear-gradient(145deg, rgba(251,146,60,0.22), rgba(20,184,166,0.24))'
                      : aeColorGrade === 'cyber_neon'
                      ? 'linear-gradient(135deg, rgba(236,72,153,0.22), rgba(6,182,212,0.24))'
                      : aeColorGrade === 'warm_luxury'
                      ? 'radial-gradient(circle, rgba(250,204,21,0.16), rgba(120,53,15,0.18))'
                      : aeColorGrade === 'moody_dark'
                      ? 'linear-gradient(180deg, rgba(15,23,42,0.24), rgba(2,6,23,0.34))'
                      : 'transparent',
                }}
              />
            )}
            {aeChromatic > 0.05 && (
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  pointerEvents: 'none',
                  boxShadow: `inset ${Math.round(aeChromatic * 4)}px 0 0 rgba(255,0,80,0.22), inset -${Math.round(aeChromatic * 4)}px 0 0 rgba(0,240,255,0.22)`,
                }}
              />
            )}
            {fxCfg.vignette && (
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  pointerEvents: 'none',
                  background: 'radial-gradient(circle, rgba(0,0,0,0) 48%, rgba(0,0,0,0.72) 100%)',
                }}
              />
            )}
            {fxCfg.letterbox && (
              <>
                <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: '9.5%', background: '#000', pointerEvents: 'none' }} />
                <div style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: '9.5%', background: '#000', pointerEvents: 'none' }} />
              </>
            )}

            {/* Live Synchronized Word-by-Word Captions Overlay (1:1 parity with FFmpeg ASS renderer) */}
            {!previewUrl && capCfg.enabled !== false && activeChunk && (
              <div
                style={{
                  position: 'absolute',
                  left: '50%',
                  width: '88%',
                  top:
                    effectivePos === 'top'
                      ? '16%'
                      : effectivePos === 'upper_middle'
                      ? '28%'
                      : effectivePos === 'gaming_seam' || (cfg.framing_mode === 'gaming_split' && !capCfg.position)
                      ? `${(Math.max(20, Math.min(60, Number(cfg.facecam_split_pct ?? layoutPreview?.top_pct ?? 33))) + 0.5).toFixed(1)}%`
                      : effectivePos === 'center'
                      ? '50%'
                      : effectivePos === 'bottom'
                      ? '85%'
                      : '76%',
                  transform: 'translate(-50%, -50%)',
                  textAlign: 'center',
                  pointerEvents: 'none',
                }}
              >
                <div
                  style={{
                    display: 'inline-block',
                    padding: effectiveBgBox ? '0.28em 0.55em' : '0.1em 0.25em',
                    borderRadius: 6,
                    background: effectiveBgBox ? hexWithAlpha(effectiveBgColor, effectiveBgOpacity) : 'transparent',
                    textShadow:
                      effectiveAnimation === 'glitch'
                        ? `-2px 0 #00F0FF, 2px 0 #FF0055, 0 2px 6px rgba(0,0,0,0.95)`
                        : `0 2px 6px rgba(0,0,0,0.95)`,
                    WebkitTextStroke: effectiveStrokeWidth > 0 ? `${Math.max(0.8, effectiveStrokeWidth * 0.65).toFixed(1)}px ${effectiveOutlineColor}` : undefined,
                    paintOrder: 'stroke fill',
                    fontFamily: `"${effectiveFontFamily}", sans-serif`,
                    fontWeight: effectiveFontWeight,
                    fontSize: `${((effectiveFontSize / 1080) * 100).toFixed(3)}cqw`,
                    lineHeight: 1.2,
                  }}
                >
                {activeChunk.words.map((w, wi) => {
                  const isActive = currentTime >= w.start && currentTime <= w.end;
                  const isSpoken = currentTime >= w.start;
                  const txt = effectiveUppercase ? w.word.toUpperCase() : w.word;
                  const hiddenTypewriter = effectiveAnimation === 'typewriter' && !isSpoken;
                  const dimmedReveal = effectiveAnimation === 'dim_reveal' && !isSpoken;
                  const activeTransform =
                    !isActive
                      ? 'scale(1)'
                      : effectiveAnimation === 'bounce_pop'
                      ? 'scale(1.22)'
                      : effectiveAnimation === 'slam'
                      ? `scale(1.26) rotate(${wi % 2 === 0 ? -3 : 3}deg)`
                      : effectiveAnimation === 'shake'
                      ? `scale(1.18) rotate(${wi % 2 === 0 ? 4 : -4}deg)`
                      : effectiveAnimation === 'slide_up'
                      ? 'translateY(-3px) scale(1.08)'
                      : effectiveAnimation === 'wave_bounce'
                      ? 'translateY(-4px) scale(1.06, 1.2)'
                      : effectiveAnimation === 'zoom_drop'
                      ? 'scale(1.14)'
                      : effectiveAnimation === 'focus_blur'
                      ? 'scale(1.1)'
                      : effectiveAnimation === 'letter_expand'
                      ? 'scale(1.08)'
                      : effectiveAnimation === 'glitch'
                      ? 'scale(1.16, 0.94) skewX(-6deg)'
                      : 'scale(1.12)';
                  const transMs = Math.max(40, Math.round(90 / effectiveAnimSpeed));
                  return (
                    <span
                      key={wi}
                      style={{
                        color:
                          isActive && effectiveAnimation === 'highlight_box'
                            ? '#09090B'
                            : isActive || (effectiveAnimation === 'karaoke_fill' && isSpoken)
                            ? effectiveHighlight
                            : effectiveTextColor,
                        background:
                          isActive && effectiveAnimation === 'highlight_box' ? effectiveHighlight : 'transparent',
                        padding: isActive && effectiveAnimation === 'highlight_box' ? '1px 6px' : undefined,
                        borderRadius: isActive && effectiveAnimation === 'highlight_box' ? 5 : undefined,
                        letterSpacing: isActive && effectiveAnimation === 'letter_expand' ? '0.08em' : undefined,
                        filter:
                          effectiveAnimation === 'focus_blur' && !isSpoken
                            ? 'blur(1.2px)'
                            : undefined,
                        textShadow:
                          isActive && effectiveAnimation === 'glow_pulse'
                            ? `0 0 12px ${effectiveHighlight}, 0 0 22px ${effectiveHighlight}, 0 2px 6px #000`
                            : undefined,
                        opacity: hiddenTypewriter ? 0 : dimmedReveal ? 0.42 : 1,
                        marginRight: 5,
                        display: 'inline-block',
                        transform: activeTransform,
                        transition: `transform ${transMs}ms ease, opacity ${transMs}ms ease, letter-spacing ${transMs}ms ease, filter ${transMs}ms ease`,
                      }}
                    >
                      {txt}
                    </span>
                  );
                })}
                </div>
              </div>
            )}

            {/* Safe-zone Overlay Guides */}
            {showSafeZones && (
              <div
                style={{
                  position: 'absolute',
                  inset: ratio === '9:16' ? '14% 10% 20% 6%' : '6% 5% 10% 5%',
                  border: '1px dashed rgba(56, 189, 248, 0.55)',
                  pointerEvents: 'none',
                  borderRadius: 6,
                }}
              />
            )}
          </div>
        </div>

        {/* Transport Bar */}
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 8 }}>
          <button className="btn btn-sm" onClick={handleUndo} disabled={!historyPast.length}><Undo2 size={13} /></button>
          <button className="btn btn-sm" onClick={handleRedo} disabled={!historyFuture.length}><Redo2 size={13} /></button>
          <button className="btn btn-sm" onClick={() => stepFrame(-1)}><SkipBack size={13} /></button>
          <button className="btn btn-sm btn-primary" onClick={togglePlay}>
            {playing ? <Pause size={13} /> : <Play size={13} />}
          </button>
          <button className="btn btn-sm" onClick={() => stepFrame(1)}><SkipForward size={13} /></button>
          <span style={{ fontFamily: 'monospace', fontSize: 12 }}>
            {currentTime.toFixed(2)}s / {totalDur.toFixed(2)}s
          </span>
          <button className="btn btn-sm" onClick={handleSplitAtPlayhead}><Scissors size={12} /> Split</button>
          <button className="btn btn-sm btn-primary" onClick={handleQuickExport} disabled={quickExporting}>
            {quickExporting ? 'Exporting...' : 'Quick Export MP4'}
          </button>
          <button className="btn btn-sm" onClick={handleGoToExport}>Batch Export →</button>
        </div>
      </div>

      {/* RIGHT PANEL: Inspector */}
      <div className="editor-right">
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginBottom: 12 }}>
          {(['framing', 'captions', 'audio', 'background', 'effects'] as const).map((tab) => (
            <button key={tab} className={`btn btn-sm ${inspectorTab === tab ? 'btn-primary' : ''}`} onClick={() => setInspectorTab(tab)}>
              {tab.charAt(0).toUpperCase() + tab.slice(1)}
            </button>
          ))}
        </div>

        {inspectorTab === 'framing' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div>
              <label className="label">Aspect Ratio</label>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6 }}>
                {RATIOS.map((r) => (
                  <button
                    key={r}
                    className={`btn btn-sm ${ratio === r ? 'btn-primary' : ''}`}
                    onClick={() => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, aspect_ratio: r } }))}
                  >
                    {r}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="label">Composition & Layout Mode</label>
              <select
                className="select"
                value={cfg.framing_mode || 'smart_crop'}
                onChange={(e) => {
                  const nextMode = e.target.value;
                  mutateEp((d) => {
                    const nextCap = { ...(d.edit_configuration.captions || {}) };
                    if (nextMode === 'gaming_split') {
                      if (!nextCap.position || nextCap.position === 'lower_middle' || nextCap.position === 'center') {
                        nextCap.position = 'gaming_seam';
                      }
                    } else if (nextCap.position === 'gaming_seam') {
                      nextCap.position = 'lower_middle';
                    }
                    return {
                      ...d,
                      edit_configuration: {
                        ...d.edit_configuration,
                        framing_mode: nextMode,
                        captions: nextCap,
                      },
                    };
                  });
                }}
              >
                <option value="smart_crop">Active-Speaker Head Track (Full Frame)</option>
                <option value="gaming_split">Gaming / ScreenShare Split (Facecam Top + Gameplay Bottom)</option>
                <option value="podcast_split">Podcast Multi-Person Split (2 Stacked / 3-Person Active Top)</option>
                <option value="fit">Fit Frame Inside Background</option>
              </select>
            </div>
            {(cfg.framing_mode === 'gaming_split') && (() => {
              const curCamCx = Number(cfg.facecam_custom?.cx ?? layoutPreview?.facecam_cx ?? 0.18);
              const curCamCy = Number(cfg.facecam_custom?.cy ?? layoutPreview?.facecam_cy ?? 0.50);
              const curCamZoom = Number(cfg.facecam_custom?.zoom ?? layoutPreview?.facecam_zoom ?? 1.0);
              const curSplitPct = Number(cfg.facecam_split_pct ?? layoutPreview?.top_pct ?? 33);
              return (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: 10, borderRadius: 8, background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}>
                <div>
                  <label className="label">Facecam Position in Source Video</label>
                  <select
                    className="select"
                    value={cfg.facecam_preset || 'auto'}
                    onChange={(e) => {
                      const nextPreset = e.target.value;
                      mutateEp((d) => ({
                        ...d,
                        edit_configuration: {
                          ...d.edit_configuration,
                          facecam_preset: nextPreset,
                          facecam_custom: nextPreset === 'custom' ? { cx: curCamCx, cy: curCamCy, zoom: curCamZoom } : undefined,
                        },
                      }));
                    }}
                  >
                    <option value="auto">Auto-Detect Facecam (Recommended)</option>
                    <option value="custom">Custom (Dragged / Zoomed)</option>
                    <option value="bottom_left">Bottom-Left Corner</option>
                    <option value="bottom_right">Bottom-Right Corner</option>
                    <option value="top_left">Top-Left Corner</option>
                    <option value="top_right">Top-Right Corner</option>
                    <option value="left_strip">Left Side Panel (ScreenShare)</option>
                    <option value="right_strip">Right Side Panel (ScreenShare)</option>
                  </select>
                </div>

                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <label className="label">Streamer Face Zoom ({curCamZoom.toFixed(2)}x)</label>
                    <div style={{ display: 'flex', gap: 4 }}>
                      <button
                        className="btn btn-sm"
                        onClick={() => mutateEp((d) => ({
                          ...d,
                          edit_configuration: {
                            ...d.edit_configuration,
                            facecam_preset: 'custom',
                            facecam_custom: { cx: curCamCx, cy: curCamCy, zoom: Math.max(0.6, Number((curCamZoom - 0.15).toFixed(2))) },
                          },
                        }))}
                        title="Make face smaller / zoom out"
                      >-</button>
                      <button
                        className="btn btn-sm"
                        onClick={() => mutateEp((d) => ({
                          ...d,
                          edit_configuration: {
                            ...d.edit_configuration,
                            facecam_preset: 'custom',
                            facecam_custom: { cx: curCamCx, cy: curCamCy, zoom: Math.min(3.0, Number((curCamZoom + 0.15).toFixed(2))) },
                          },
                        }))}
                        title="Make face larger / zoom in"
                      >+</button>
                    </div>
                  </div>
                  <input
                    type="range"
                    min="0.6"
                    max="3.0"
                    step="0.05"
                    value={curCamZoom}
                    onChange={(e) => mutateEp((d) => ({
                      ...d,
                      edit_configuration: {
                        ...d.edit_configuration,
                        facecam_preset: 'custom',
                        facecam_custom: { cx: curCamCx, cy: curCamCy, zoom: Number(e.target.value) },
                      },
                    }))}
                    style={{ width: '100%' }}
                  />
                </div>

                <div>
                  <label className="label">Top Facecam Box Size ({Math.round(curSplitPct)}% Top / {Math.round(100 - curSplitPct)}% Game)</label>
                  <input
                    type="range"
                    min="22"
                    max="55"
                    step="1"
                    value={curSplitPct}
                    onChange={(e) => mutateEp((d) => ({
                      ...d,
                      edit_configuration: { ...d.edit_configuration, facecam_split_pct: Number(e.target.value) },
                    }))}
                    style={{ width: '100%' }}
                  />
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <div>
                    <label className="label">Face X ({Math.round(curCamCx * 100)}%)</label>
                    <input
                      type="range"
                      min="0.05"
                      max="0.95"
                      step="0.01"
                      value={curCamCx}
                      onChange={(e) => mutateEp((d) => ({
                        ...d,
                        edit_configuration: {
                          ...d.edit_configuration,
                          facecam_preset: 'custom',
                          facecam_custom: { cx: Number(e.target.value), cy: curCamCy, zoom: curCamZoom },
                        },
                      }))}
                      style={{ width: '100%' }}
                    />
                  </div>
                  <div>
                    <label className="label">Face Y ({Math.round(curCamCy * 100)}%)</label>
                    <input
                      type="range"
                      min="0.05"
                      max="0.95"
                      step="0.01"
                      value={curCamCy}
                      onChange={(e) => mutateEp((d) => ({
                        ...d,
                        edit_configuration: {
                          ...d.edit_configuration,
                          facecam_preset: 'custom',
                          facecam_custom: { cx: curCamCx, cy: Number(e.target.value), zoom: curCamZoom },
                        },
                      }))}
                      style={{ width: '100%' }}
                    />
                  </div>
                </div>

                <button
                  className="btn btn-sm"
                  onClick={() => mutateEp((d) => ({
                    ...d,
                    edit_configuration: {
                      ...d.edit_configuration,
                      facecam_preset: 'auto',
                      facecam_custom: undefined,
                      facecam_split_pct: 33,
                    },
                  }))}
                >
                  Reset to Auto-Detect
                </button>
              </div>
              );
            })()}
            <div>
              <label className="label">Playback Speed ({(cfg.speed ?? 1).toFixed(2)}x)</label>
              <input
                type="range" min="0.5" max="2.0" step="0.05" value={cfg.speed ?? 1}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, speed: Number(e.target.value) } }))}
                style={{ width: '100%' }}
              />
            </div>
          </div>
        )}

        {inspectorTab === 'captions' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
              <input
                type="checkbox"
                checked={capCfg.enabled !== false}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, enabled: e.target.checked } } }))}
              />
              Enable Word-by-Word Captions
            </label>
            <div>
              <label className="label">Caption Style Preset ({Object.keys(presets?.caption_presets || {}).length || 28} Templates)</label>
              <select
                className="select"
                value={capCfg.preset_id || 'yellow_highlighted'}
                onChange={(e) => {
                  const nextId = e.target.value;
                  const chosen = (presets?.caption_presets || {})[nextId] || {};
                  mutateEp((d) => ({
                    ...d,
                    edit_configuration: {
                      ...d.edit_configuration,
                      captions: {
                        ...capCfg,
                        preset_id: nextId,
                        animation: chosen.animation || undefined,
                        font_family: undefined,
                        highlight_color: chosen.highlight_color || undefined,
                        text_color: undefined,
                        font_size: undefined,
                        uppercase: undefined,
                        max_words_per_line: undefined,
                        background_box: undefined,
                      },
                    },
                  }));
                }}
              >
                <optgroup label="Podcast Studio Templates">
                  {Object.values(presets?.caption_presets || {})
                    .filter((p: any) => p.category === 'podcast' || p.id.includes('podcast') || p.id === 'minimal' || p.id === 'cinematic')
                    .map((p: any) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                </optgroup>
                <optgroup label="Viral, Streamer & Creator Templates">
                  {Object.values(presets?.caption_presets || {})
                    .filter((p: any) => p.category !== 'podcast' && !p.id.includes('podcast') && p.id !== 'minimal' && p.id !== 'cinematic')
                    .map((p: any) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                </optgroup>
              </select>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 6 }}>
                {[
                  { id: 'podcast_diary_ceo', lbl: 'Diary CEO' },
                  { id: 'podcast_rogan_bold', lbl: 'Studio Punch' },
                  { id: 'podcast_williamson', lbl: 'Editorial' },
                  { id: 'podcast_shetty_warm', lbl: 'Blur Story' },
                  { id: 'podcast_emerald_pill', lbl: 'Emerald Pill' },
                  { id: 'podcast_gold_luxury', lbl: 'Gold Serif' },
                ].map((qt) => (
                  <button
                    key={qt.id}
                    className={`btn btn-sm ${capCfg.preset_id === qt.id ? 'btn-primary' : ''}`}
                    style={{ fontSize: 10.5, padding: '2px 7px' }}
                    onClick={() => {
                      const chosen = (presets?.caption_presets || {})[qt.id] || {};
                      mutateEp((d) => ({
                        ...d,
                        edit_configuration: {
                          ...d.edit_configuration,
                          captions: {
                            ...capCfg,
                            preset_id: qt.id,
                            animation: chosen.animation || undefined,
                            font_family: undefined,
                            highlight_color: chosen.highlight_color || undefined,
                            text_color: undefined,
                            font_size: undefined,
                            uppercase: undefined,
                            max_words_per_line: undefined,
                            background_box: undefined,
                          },
                        },
                      }));
                    }}
                  >
                    {qt.lbl}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="label">Caption Font (Viral & Premium)</label>
              <select
                className="select"
                value={effectiveFontFamily}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, font_family: e.target.value } } }))}
              >
                <optgroup label="Viral Short-Form Fonts">
                  <option value="Coolvetica">Coolvetica (TikTok / CapCut Viral)</option>
                  <option value="Coolvetica Heavy Comp">Coolvetica Heavy Compressed</option>
                  <option value="Modica Pro Black">Modica Pro Black (Bold Creator)</option>
                  <option value="PF Fusion Sans Pro Black">PF Fusion Sans Pro Black</option>
                  <option value="Impact">Impact (MrBeast / Hormozi Thick)</option>
                  <option value="Arial Black">Arial Black (Chunky Punch)</option>
                  <option value="Segoe UI Black">Segoe UI Black</option>
                  <option value="Franklin Gothic Heavy">Franklin Gothic Heavy</option>
                  <option value="Rockwell Extra Bold">Rockwell Extra Bold</option>
                </optgroup>
                <optgroup label="Premium & Editorial Fonts">
                  <option value="Inter">Inter Clean</option>
                  <option value="Roboto">Roboto (YouTube Sans)</option>
                  <option value="Bahnschrift SemiBold">Bahnschrift SemiBold</option>
                  <option value="Bodoni MT Black">Bodoni MT Black (Luxury Serif)</option>
                  <option value="Georgia">Georgia (Editorial Documentary)</option>
                  <option value="Baskerville Old Face">Baskerville Old Face</option>
                  <option value="Copperplate Gothic Bold">Copperplate Gothic Bold</option>
                  <option value="Century Gothic">Century Gothic</option>
                  <option value="Trebuchet MS">Trebuchet MS</option>
                  <option value="Cascadia Code SemiBold">Cascadia Code SemiBold</option>
                  <option value="Consolas">Consolas (Typewriter)</option>
                </optgroup>
              </select>
            </div>
            <div>
              <label className="label">Caption Animation Effect (15 Effects)</label>
              <select
                className="select"
                value={effectiveAnimation}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, animation: e.target.value } } }))}
              >
                <optgroup label="Podcast & Editorial Animations">
                  <option value="dim_reveal">Podcast Dim-to-Bright Reveal</option>
                  <option value="focus_blur">Blur-to-Sharp Focus</option>
                  <option value="zoom_drop">Zoom-Drop Settle</option>
                  <option value="letter_expand">Cinematic Letter Expand</option>
                  <option value="wave_bounce">Smooth Wave Bounce</option>
                  <option value="slide_up">Slide Up Fade</option>
                  <option value="typewriter">Typewriter Word Reveal</option>
                  <option value="karaoke_fill">Smooth Karaoke Wipe</option>
                  <option value="highlight_box">Highlight Pill Box</option>
                </optgroup>
                <optgroup label="Viral & High-Energy Animations">
                  <option value="pop">Classic Word Pop</option>
                  <option value="bounce_pop">Hormozi Bounce Pop</option>
                  <option value="slam">MrBeast Slam Tilt</option>
                  <option value="glow_pulse">Neon Glow Pulse</option>
                  <option value="shake">Hype / Rage Shake</option>
                  <option value="glitch">RGB Glitch Pop</option>
                </optgroup>
              </select>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <div>
                <label className="label">Words / Line</label>
                <select
                  className="select"
                  value={capCfg.max_words_per_line ?? ''}
                  onChange={(e) => mutateEp((d) => ({
                    ...d,
                    edit_configuration: {
                      ...d.edit_configuration,
                      captions: { ...capCfg, max_words_per_line: e.target.value ? Number(e.target.value) : undefined },
                    },
                  }))}
                >
                  <option value="">Preset ({activePreset.max_words_per_line || 4})</option>
                  <option value="1">1 Word (Punchy)</option>
                  <option value="2">2 Words (Fast)</option>
                  <option value="3">3 Words (Viral)</option>
                  <option value="4">4 Words</option>
                  <option value="5">5 Words</option>
                  <option value="6">6 Words</option>
                </select>
              </div>
              <div>
                <label className="label">Safe Position</label>
                <select
                  className="select"
                  value={effectivePos}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, position: e.target.value } } }))}
                >
                  <option value="top">Top</option>
                  <option value="upper_middle">Upper-Middle</option>
                  <option value="gaming_seam">Split Seam (Gaming Top/Bottom)</option>
                  <option value="center">Center</option>
                  <option value="lower_middle">Lower-Middle</option>
                  <option value="bottom">Bottom</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Animation Speed ({effectiveAnimSpeed.toFixed(1)}x)</label>
              <input
                type="range"
                min="0.6"
                max="2.0"
                step="0.1"
                value={effectiveAnimSpeed}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, animation_speed: Number(e.target.value) } } }))}
                style={{ width: '100%' }}
              />
            </div>
            <div>
              <label className="label">Font Size ({effectiveFontSize}px)</label>
              <input
                type="range"
                min="34"
                max="76"
                step="2"
                value={effectiveFontSize}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, font_size: Number(e.target.value) } } }))}
                style={{ width: '100%' }}
              />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <div>
                <label className="label">Text Color</label>
                <input
                  type="color"
                  value={effectiveTextColor}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, text_color: e.target.value } } }))}
                />
              </div>
              <div>
                <label className="label">Highlight Color</label>
                <input
                  type="color"
                  value={effectiveHighlight}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, highlight_color: e.target.value } } }))}
                />
              </div>
            </div>
            <div style={{ display: 'flex', gap: 14, fontSize: 12 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input
                  type="checkbox"
                  checked={Boolean(effectiveUppercase)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, uppercase: e.target.checked } } }))}
                />
                ALL CAPS
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input
                  type="checkbox"
                  checked={Boolean(effectiveBgBox)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, captions: { ...capCfg, background_box: e.target.checked } } }))}
                />
                Box Backdrop
              </label>
            </div>
          </div>
        )}

        {inspectorTab === 'audio' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div>
              <label className="label">Original Speech Volume ({Math.round((audioCfg.original_volume ?? 1) * 100)}%)</label>
              <input type="range" min="0" max="1.5" step="0.05" value={audioCfg.original_volume ?? 1.0}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, audio: { ...audioCfg, original_volume: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">Background Music Volume ({Math.round((audioCfg.music_volume ?? 0.5) * 100)}%)</label>
              <input type="range" min="0" max="1.0" step="0.05" value={audioCfg.music_volume ?? 0.5}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, audio: { ...audioCfg, music_volume: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">Sound Effects Volume ({Math.round((audioCfg.sfx_volume ?? 0.65) * 100)}%)</label>
              <input type="range" min="0" max="1.5" step="0.05" value={audioCfg.sfx_volume ?? 0.65}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, audio: { ...audioCfg, sfx_volume: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
              <input
                type="checkbox"
                checked={audioCfg.speech_ducking !== false}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, audio: { ...audioCfg, speech_ducking: e.target.checked } } }))}
              />
              Speech-First Automatic Music Ducking
            </label>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
              <input
                type="checkbox"
                checked={audioCfg.censor_profanity !== false}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, audio: { ...audioCfg, censor_profanity: e.target.checked } } }))}
              />
              Auto-Mute & Mask Profanity (F***, N****, etc.)
            </label>
            <div>
              <label className="label">Extra Words to Mute & Mask (comma-separated)</label>
              <input
                className="input"
                placeholder="e.g. damn, hell, customword"
                value={(audioCfg.custom_profanity_words || []).join(', ')}
                onChange={(e) =>
                  mutateEp((d) => ({
                    ...d,
                    edit_configuration: {
                      ...d.edit_configuration,
                      audio: {
                        ...audioCfg,
                        custom_profanity_words: e.target.value
                          .split(',')
                          .map((w) => w.trim())
                          .filter(Boolean),
                      },
                    },
                  }))
                }
              />
            </div>
          </div>
        )}

        {inspectorTab === 'background' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div>
              <label className="label">Background Mode</label>
              <select
                className="select"
                value={bgCfg.mode || 'blurred_video'}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, background: { ...bgCfg, mode: e.target.value } } }))}
              >
                {BG_MODES.map((b) => (
                  <option key={b.id} value={b.id}>{b.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Blur Intensity ({bgCfg.blur_intensity ?? 20})</label>
              <input type="range" min="4" max="45" step="1" value={bgCfg.blur_intensity ?? 20}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, background: { ...bgCfg, blur_intensity: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
          </div>
        )}

        {inspectorTab === 'effects' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div>
              <label className="label">Adobe After Effects One-Click Looks</label>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                {[
                  {
                    id: 'none',
                    label: 'Clean Raw',
                    cfg: { ae_preset: 'none', color_grade: 'none', brightness: 0, contrast: 1, saturation: 1, clarity: 0, glow: 0, chromatic_aberration: 0, film_grain: 0, camera_motion: 'none', sharpen: false, vignette: false, letterbox: false, hook_flash: false, black_and_white: false },
                  },
                  {
                    id: 'ae_viral_podcast',
                    label: 'AE Viral Podcast',
                    cfg: { ae_preset: 'ae_viral_podcast', color_grade: 'vibrant_pop', brightness: 0.02, contrast: 1.08, saturation: 1.12, clarity: 0.55, glow: 0.22, chromatic_aberration: 0, film_grain: 0, camera_motion: 'slow_zoom_in', sharpen: true, vignette: true, letterbox: false, hook_flash: false, black_and_white: false },
                  },
                  {
                    id: 'ae_teal_orange',
                    label: 'AE Teal & Orange',
                    cfg: { ae_preset: 'ae_teal_orange', color_grade: 'teal_orange', brightness: 0, contrast: 1.1, saturation: 1.15, clarity: 0.5, glow: 0.18, chromatic_aberration: 0, film_grain: 0.25, camera_motion: 'slow_zoom_in', sharpen: true, vignette: true, letterbox: true, hook_flash: false, black_and_white: false },
                  },
                  {
                    id: 'ae_warm_luxury',
                    label: 'AE Warm Luxury',
                    cfg: { ae_preset: 'ae_warm_luxury', color_grade: 'warm_luxury', brightness: 0.02, contrast: 1.06, saturation: 1.08, clarity: 0.45, glow: 0.32, chromatic_aberration: 0, film_grain: 0.18, camera_motion: 'slow_zoom_in', sharpen: true, vignette: true, letterbox: false, hook_flash: false, black_and_white: false },
                  },
                  {
                    id: 'ae_hype_gaming',
                    label: 'AE Hype Gaming HDR',
                    cfg: { ae_preset: 'ae_hype_gaming', color_grade: 'vibrant_pop', brightness: 0.03, contrast: 1.14, saturation: 1.25, clarity: 0.8, glow: 0.3, chromatic_aberration: 0.28, film_grain: 0, camera_motion: 'zoom_pulse', sharpen: true, vignette: false, letterbox: false, hook_flash: true, black_and_white: false },
                  },
                  {
                    id: 'ae_cyber_neon',
                    label: 'AE Cyber Neon RGB',
                    cfg: { ae_preset: 'ae_cyber_neon', color_grade: 'cyber_neon', brightness: -0.02, contrast: 1.16, saturation: 1.28, clarity: 0.65, glow: 0.45, chromatic_aberration: 0.55, film_grain: 0.15, camera_motion: 'handheld_drift', sharpen: true, vignette: true, letterbox: false, hook_flash: true, black_and_white: false },
                  },
                  {
                    id: 'ae_moody_dark',
                    label: 'AE Moody Cinema',
                    cfg: { ae_preset: 'ae_moody_dark', color_grade: 'moody_dark', brightness: -0.03, contrast: 1.14, saturation: 0.88, clarity: 0.5, glow: 0.15, chromatic_aberration: 0, film_grain: 0.35, camera_motion: 'slow_zoom_in', sharpen: true, vignette: true, letterbox: true, hook_flash: false, black_and_white: false },
                  },
                  {
                    id: 'ae_vintage_vhs',
                    label: 'AE 35mm Vintage',
                    cfg: { ae_preset: 'ae_vintage_vhs', color_grade: 'vintage_film', brightness: 0.03, contrast: 0.96, saturation: 0.85, clarity: 0.2, glow: 0.28, chromatic_aberration: 0.42, film_grain: 0.65, camera_motion: 'handheld_drift', sharpen: false, vignette: true, letterbox: false, hook_flash: false, black_and_white: false },
                  },
                ].map((p) => (
                  <button
                    key={p.id}
                    className={`btn btn-sm ${(fxCfg.ae_preset || 'none') === p.id ? 'btn-primary' : ''}`}
                    style={{ fontSize: 11, justifyContent: 'center' }}
                    onClick={() =>
                      mutateEp((d) => ({
                        ...d,
                        edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ...p.cfg } },
                      }))
                    }
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <div>
                <label className="label">AE Color Grade</label>
                <select
                  className="select"
                  value={aeColorGrade}
                  onChange={(e) =>
                    mutateEp((d) => ({
                      ...d,
                      edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', color_grade: e.target.value } },
                    }))
                  }
                >
                  <option value="none">Natural / None</option>
                  <option value="vibrant_pop">Vibrant Creator Pop</option>
                  <option value="teal_orange">Cinema Teal & Orange</option>
                  <option value="warm_luxury">Warm Studio Luxury</option>
                  <option value="moody_dark">Moody Dark Thriller</option>
                  <option value="cyber_neon">Cyberpunk Neon</option>
                  <option value="vintage_film">Vintage 35mm Film</option>
                </select>
              </div>
              <div>
                <label className="label">AE Camera Motion</label>
                <select
                  className="select"
                  value={aeMotion}
                  onChange={(e) =>
                    mutateEp((d) => ({
                      ...d,
                      edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', camera_motion: e.target.value } },
                    }))
                  }
                >
                  <option value="none">Static</option>
                  <option value="slow_zoom_in">Slow Cinematic Zoom-In</option>
                  <option value="zoom_pulse">Beat Emphasis Pulse</option>
                  <option value="handheld_drift">AE Wiggle Camera Float</option>
                </select>
              </div>
            </div>

            <div>
              <label className="label">AE Deep Glow / Bloom ({Math.round(aeGlow * 100)}%)</label>
              <input type="range" min="0" max="1" step="0.05" value={aeGlow}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', glow: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">AE Clarity / Crisp Unsharp ({Math.round(aeClarity * 100)}%)</label>
              <input type="range" min="0" max="1" step="0.05" value={aeClarity}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', clarity: Number(e.target.value), sharpen: Number(e.target.value) > 0 } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">AE Chromatic RGB Shift ({Math.round(aeChromatic * 100)}%)</label>
              <input type="range" min="0" max="1" step="0.05" value={aeChromatic}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', chromatic_aberration: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">AE 35mm Film Grain ({Math.round(aeGrain * 100)}%)</label>
              <input type="range" min="0" max="1" step="0.05" value={aeGrain}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, ae_preset: 'custom', film_grain: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>

            <div>
              <label className="label">Brightness ({(fxCfg.brightness ?? 0).toFixed(2)})</label>
              <input type="range" min="-0.4" max="0.4" step="0.05" value={fxCfg.brightness ?? 0}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, brightness: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">Contrast ({(fxCfg.contrast ?? 1).toFixed(2)})</label>
              <input type="range" min="0.6" max="1.6" step="0.05" value={fxCfg.contrast ?? 1}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, contrast: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div>
              <label className="label">Saturation ({(fxCfg.saturation ?? 1).toFixed(2)})</label>
              <input type="range" min="0" max="2.0" step="0.05" value={fxCfg.saturation ?? 1}
                onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, saturation: Number(e.target.value) } } }))}
                style={{ width: '100%' }} />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                <input type="checkbox" checked={Boolean(fxCfg.hook_flash)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, hook_flash: e.target.checked } } }))} />
                AE White Flash Open
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                <input type="checkbox" checked={Boolean(fxCfg.letterbox)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, letterbox: e.target.checked } } }))} />
                2.35:1 Cinema Bars
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                <input type="checkbox" checked={Boolean(fxCfg.vignette)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, vignette: e.target.checked } } }))} />
                Cinema Vignette
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                <input type="checkbox" checked={Boolean(fxCfg.black_and_white)}
                  onChange={(e) => mutateEp((d) => ({ ...d, edit_configuration: { ...d.edit_configuration, effects: { ...fxCfg, black_and_white: e.target.checked } } }))} />
                Black & White
              </label>
            </div>
          </div>
        )}
      </div>

      {/* BOTTOM PANEL: Multi-Track Timeline */}
      <div className="editor-timeline">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 12px', borderBottom: '1px solid var(--border-subtle)', background: '#111520' }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <span style={{ fontWeight: 600, fontSize: 12 }}>Multi-Track Timeline</span>
            <span className="badge">Autosave Active</span>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>Zoom:</span>
            <input type="range" min="1" max="4" step="0.25" value={timelineZoom} onChange={(e) => setTimelineZoom(Number(e.target.value))} />
          </div>
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '6px 10px' }}>
          {tracks.map((tr: any, trIdx: number) => (
            <div key={tr.id} style={{ display: 'grid', gridTemplateColumns: '185px 1fr', gap: 8, alignItems: 'center', marginBottom: 4 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '4px 8px', background: '#141925', borderRadius: 5, fontSize: 11.5 }}>
                <span>{tr.name}</span>
                <div style={{ display: 'flex', gap: 4 }}>
                  <button
                    className="btn btn-sm"
                    style={{ padding: '2px 4px' }}
                    onClick={() => mutateEp((d) => { d.timeline_configuration.tracks[trIdx].locked = !tr.locked; return d; })}
                  >
                    {tr.locked ? <Lock size={11} /> : <Unlock size={11} />}
                  </button>
                  <button
                    className="btn btn-sm"
                    style={{ padding: '2px 4px' }}
                    onClick={() => mutateEp((d) => { d.timeline_configuration.tracks[trIdx].muted = !tr.muted; return d; })}
                  >
                    {tr.muted ? <VolumeX size={11} /> : <Volume2 size={11} />}
                  </button>
                  <button
                    className="btn btn-sm"
                    style={{ padding: '2px 4px' }}
                    onClick={() => mutateEp((d) => { d.timeline_configuration.tracks[trIdx].visible = !tr.visible; return d; })}
                  >
                    {tr.visible === false ? <EyeOff size={11} /> : <Eye size={11} />}
                  </button>
                </div>
              </div>

              <div
                style={{
                  position: 'relative',
                  height: 26,
                  background: '#090c12',
                  borderRadius: 5,
                  border: '1px solid #1e2536',
                  overflow: 'hidden',
                  width: `${100 * timelineZoom}%`,
                }}
                onClick={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
                  const t = pct * totalDur;
                  setCurrentTime(t);
                  if (videoRef.current) videoRef.current.currentTime = t;
                }}
              >
                {/* Audio waveform visualization on audio track */}
                {tr.type === 'audio' && waveform.length > 0 && (
                  <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', gap: 1, padding: '0 2px', opacity: 0.45 }}>
                    {waveform.map((pk, idx) => (
                      <div key={idx} style={{ flex: 1, height: `${Math.max(10, pk * 100)}%`, background: '#22c55e', borderRadius: 1 }} />
                    ))}
                  </div>
                )}

                {(tr.items || []).map((it: any, itemIdx: number) => {
                  const leftPct = (it.start / totalDur) * 100;
                  const widthPct = Math.max(4, ((it.end - it.start) / totalDur) * 100);
                  return (
                    <div
                      key={it.id}
                      style={{
                        position: 'absolute',
                        left: `${leftPct}%`,
                        width: `${widthPct}%`,
                        top: 2,
                        bottom: 2,
                        background: tr.type === 'video' ? 'rgba(99,102,241,0.45)' : 'rgba(34,197,94,0.35)',
                        border: '1px solid rgba(255,255,255,0.2)',
                        borderRadius: 4,
                        padding: '0 6px',
                        fontSize: 10.5,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                      }}
                    >
                      <span>{it.label}</span>
                      {!tr.locked && tr.items.length > 1 && (
                        <span style={{ display: 'flex', gap: 4 }}>
                          <Copy
                            size={10}
                            style={{ cursor: 'pointer' }}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              mutateEp((d) => {
                                d.timeline_configuration.tracks[trIdx].items.push({ ...it, id: `${it.id}_dup_${Date.now()}` });
                                return d;
                              });
                            }}
                          />
                          <Trash2
                            size={10}
                            style={{ cursor: 'pointer' }}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              mutateEp((d) => {
                                d.timeline_configuration.tracks[trIdx].items.splice(itemIdx, 1);
                                return d;
                              });
                            }}
                          />
                        </span>
                      )}
                    </div>
                  );
                })}

                {/* Playhead */}
                <div
                  style={{
                    position: 'absolute',
                    left: `${(currentTime / totalDur) * 100}%`,
                    top: 0,
                    bottom: 0,
                    width: 2,
                    background: '#ef4444',
                    pointerEvents: 'none',
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
