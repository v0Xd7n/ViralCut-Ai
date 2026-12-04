const DEFAULT_BASE = 'http://127.0.0.1:8765';

let cachedBase = DEFAULT_BASE;

export async function initApiBase(): Promise<string> {
  if (window.viralcut?.getBackendUrl) {
    try {
      cachedBase = await window.viralcut.getBackendUrl();
    } catch {
      cachedBase = DEFAULT_BASE;
    }
  }
  return cachedBase;
}

export function getBaseUrl(): string {
  return cachedBase;
}

export function apiUrl(path: string): string {
  return `${cachedBase}/api/v1${path}`;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    headers: init?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<any>('/health'),
  dashboardStats: () => request<any>('/dashboard/stats'),
  presets: () => request<any>('/presets'),

  // Projects
  listProjects: () => request<any[]>('/projects'),
  createProject: (body: { name: string; description?: string }) =>
    request<any>('/projects', { method: 'POST', body: JSON.stringify(body) }),
  updateProject: (id: string, body: { name?: string; description?: string }) =>
    request<any>(`/projects/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteProject: (id: string) => request<any>(`/projects/${id}`, { method: 'DELETE' }),
  getProjectStorageSummary: () =>
    request<{ projects_mb: number; clips_mb: number; cache_mb: number; thumbnails_mb: number; total_mb: number }>(
      '/projects/storage-summary'
    ),
  cleanupProjectStorage: () =>
    request<{
      deleted_files: number;
      freed_mb: number;
      storage: { projects_mb: number; clips_mb: number; cache_mb: number; thumbnails_mb: number; total_mb: number };
    }>('/projects/cleanup-storage', { method: 'POST' }),

  // Videos
  listVideos: (params?: Record<string, string>) => {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return request<any[]>(`/videos${qs}`);
  },
  importLocalPaths: (paths: string[], project_id?: string) =>
    request<{ imported: any[]; errors: any[] }>('/videos/import', {
      method: 'POST',
      body: JSON.stringify({ paths, project_id }),
    }),
  uploadVideos: (
    files: File[],
    project_id?: string,
    onProgress?: (percent: number, stage: string, detail?: string) => void
  ) =>
    new Promise<{ imported: any[]; errors: any[] }>((resolve, reject) => {
      const fd = new FormData();
      files.forEach((f) => fd.append('files', f));
      if (project_id) fd.append('project_id', project_id);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', apiUrl('/videos/import/upload'));
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onProgress) {
          const pct = Math.min(95, Math.round((ev.loaded / Math.max(1, ev.total)) * 95));
          const mbDone = (ev.loaded / 1048576).toFixed(1);
          const mbTot = (ev.total / 1048576).toFixed(1);
          onProgress(pct, 'Uploading files...', `${mbDone} / ${mbTot} MB`);
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress?.(100, 'Import complete!', `${files.length} file(s) ready`);
          try {
            resolve(JSON.parse(xhr.responseText));
          } catch (e) {
            reject(e);
          }
        } else {
          let msg = `HTTP ${xhr.status}`;
          try {
            const d = JSON.parse(xhr.responseText);
            msg = d.detail || d.message || msg;
          } catch {
            if (xhr.responseText) msg = xhr.responseText;
          }
          reject(new Error(msg));
        }
      };
      xhr.onerror = () => reject(new Error('Network error while uploading videos'));
      xhr.send(fd);
    }),
  importFromSource: (body: {
    project_id?: string;
    source_type: string;
    source_reference: string;
    download_permitted?: boolean;
    options?: Record<string, any>;
  }) => request<any>('/videos/import/source', { method: 'POST', body: JSON.stringify(body) }),
  importFromSourceAsync: (body: {
    project_id?: string;
    source_type: string;
    source_reference: string;
    download_permitted?: boolean;
    options?: Record<string, any>;
  }) => request<{ job_id: string; status: string }>('/videos/import/source-async', { method: 'POST', body: JSON.stringify(body) }),
  getImportJob: (jobId: string) => request<any>(`/videos/import/jobs/${jobId}`),
  cancelImportJob: (jobId: string) => request<any>(`/videos/import/jobs/${jobId}/cancel`, { method: 'POST' }),
  deleteVideo: (id: string) => request<any>(`/videos/${id}`, { method: 'DELETE' }),
  getWaveform: (id: string, bins = 240) => request<{ peaks: number[] }>(`/videos/${id}/waveform?bins=${bins}`),

  // Analysis & Transcripts
  startAnalysis: (videoId: string, body: Record<string, unknown>) =>
    request<any>(`/videos/${videoId}/analyze`, { method: 'POST', body: JSON.stringify(body) }),
  getAnalysisJob: (jobId: string) => request<any>(`/analysis/${jobId}`),
  listVideoJobs: (videoId: string) => request<any[]>(`/videos/${videoId}/analysis-jobs`),
  cancelAnalysis: (jobId: string) => request<any>(`/analysis/${jobId}/cancel`, { method: 'POST' }),
  getTranscript: (videoId: string) => request<any[]>(`/videos/${videoId}/transcript`),
  updateTranscriptSegment: (videoId: string, segId: string, body: Record<string, unknown>) =>
    request<any>(`/videos/${videoId}/transcript/${segId}`, { method: 'PUT', body: JSON.stringify(body) }),
  importTranscriptFile: (videoId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<any[]>(`/videos/${videoId}/transcript/import`, { method: 'POST', body: fd });
  },

  // Moments
  listVideoMoments: (videoId: string) => request<any[]>(`/videos/${videoId}/moments`),
  listAllMoments: (params?: Record<string, string>) => {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return request<any[]>(`/moments${qs}`);
  },
  updateMoment: (momentId: string, body: Record<string, unknown>) =>
    request<any>(`/moments/${momentId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  submitFeedback: (momentId: string, feedback_type: string, creator_profile_id?: string) =>
    request<any>(`/moments/${momentId}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ feedback_type, creator_profile_id }),
    }),
  regenerateTitles: (momentId: string) => request<any>(`/moments/${momentId}/titles`, { method: 'POST' }),

  // Clips
  generateClip: (momentId: string, body: Record<string, unknown>) =>
    request<any>(`/moments/${momentId}/generate-clip`, { method: 'POST', body: JSON.stringify(body) }),
  suggestMashup: (videoId: string) =>
    request<{
      video_id: string;
      title: string;
      total_duration: number;
      parts: Array<{
        moment_id?: string | null;
        start_time: number;
        end_time: number;
        duration: number;
        role: string;
        viral_score: number;
        label: string;
        transcript: string;
      }>;
    }>(`/videos/${videoId}/suggest-mashup`, { method: 'POST' }),
  mergeMomentParts: (body: {
    video_id: string;
    parts: Array<{ moment_id?: string | null; start_time: number; end_time: number }>;
    name?: string;
    aspect_ratio?: string;
    variation_type?: string;
    opening_style?: string;
  }) => request<any>('/clips/merge-moments', { method: 'POST', body: JSON.stringify(body) }),
  importDirectClip: (file_path: string, aspect_ratio = '9:16', project_id?: string) =>
    request<any>('/clips/import-direct', {
      method: 'POST',
      body: JSON.stringify({ file_path, aspect_ratio, project_id }),
    }),
  createVariations: (clipId: string) => request<any[]>(`/clips/${clipId}/variations`, { method: 'POST' }),
  listClips: (params?: Record<string, string>) => {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return request<any[]>(`/clips${qs}`);
  },

  // Editing Projects
  createEditingProject: (body: { clip_id: string; title?: string; editing_style?: string; aspect_ratio?: string }) =>
    request<any>('/editing-projects', { method: 'POST', body: JSON.stringify(body) }),
  listEditingProjects: () => request<any[]>('/editing-projects'),
  getEditingProject: (id: string) => request<any>(`/editing-projects/${id}`),
  updateEditingProject: (id: string, body: Record<string, unknown>) =>
    request<any>(`/editing-projects/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteEditingProject: (id: string) =>
    request<{ deleted: boolean; editing_project_id: string }>(`/editing-projects/${id}`, { method: 'DELETE' }),
  applyPreset: (id: string, style: string) =>
    request<any>(`/editing-projects/${id}/apply-preset?style=${encodeURIComponent(style)}`, { method: 'POST' }),
  suggestMemes: (id: string) => request<{ suggestions: any[] }>(`/editing-projects/${id}/suggest-memes`, { method: 'POST' }),
  suggestMusic: (id: string, mood = '') =>
    request<{ tracks: any[] }>(`/editing-projects/${id}/suggest-music?mood=${encodeURIComponent(mood)}`, { method: 'POST' }),
  getEditingProjectCaptions: (id: string, censor = true, customWordsCsv = '') =>
    request<{
      chunks: Array<{ start: number; end: number; words: Array<{ word: string; start: number; end: number }> }>;
      mute_intervals: Array<{ start: number; end: number }>;
      preset: Record<string, any>;
    }>(
      `/editing-projects/${id}/captions?censor=${censor}&custom_words_csv=${encodeURIComponent(customWordsCsv)}`
    ),
  getLayoutPreview: (
    id: string,
    framingMode: string,
    aspectRatio: string,
    facecamPreset = 'auto',
    opts?: { cx?: number; cy?: number; zoom?: number; splitPct?: number }
  ) => {
    const qs = new URLSearchParams({
      framing_mode: framingMode,
      aspect_ratio: aspectRatio,
      facecam_preset: facecamPreset,
    });
    if (opts?.cx !== undefined) qs.set('facecam_cx', String(opts.cx));
    if (opts?.cy !== undefined) qs.set('facecam_cy', String(opts.cy));
    if (opts?.zoom !== undefined) qs.set('facecam_zoom', String(opts.zoom));
    if (opts?.splitPct !== undefined) qs.set('facecam_split_pct', String(opts.splitPct));
    return request<any>(`/editing-projects/${id}/layout-preview?${qs.toString()}`);
  },
  renderPreview: (id: string) => request<{ preview_file: string; stream_url: string }>(`/editing-projects/${id}/render`, { method: 'POST' }),

  // Assets
  listAssets: (assetType?: string) => request<any[]>(assetType ? `/assets?asset_type=${assetType}` : '/assets'),
  uploadAsset: (fd: FormData) => request<any>('/assets/upload', { method: 'POST', body: fd }),
  importMusicUrl: (body: { url: string; name?: string; category?: string; mood?: string }) =>
    request<any>('/assets/import-url', { method: 'POST', body: JSON.stringify(body) }),
  deleteAsset: (id: string) => request<any>(`/assets/${id}`, { method: 'DELETE' }),

  // Exports
  enqueueExports: (items: any[]) => request<any[]>('/exports', { method: 'POST', body: JSON.stringify({ items }) }),
  listExports: () => request<any[]>('/exports'),
  cancelExport: (id: string) => request<any>(`/exports/${id}/cancel`, { method: 'POST' }),
  retryExport: (id: string) => request<any>(`/exports/${id}/retry`, { method: 'POST' }),

  // Profiles & Settings & Integrations
  listProfiles: () => request<any[]>('/creator-profiles'),
  createProfile: (body: Record<string, unknown>) =>
    request<any>('/creator-profiles', { method: 'POST', body: JSON.stringify(body) }),
  deleteProfile: (id: string) => request<any>(`/creator-profiles/${id}`, { method: 'DELETE' }),
  getSettings: () => request<any>('/settings'),
  updateSettings: (body: Record<string, unknown>) =>
    request<any>('/settings', { method: 'PUT', body: JSON.stringify(body) }),
  clearCache: () => request<any>('/settings/clear-cache', { method: 'POST' }),
  testGeminiKey: () => request<{ ok: boolean; model: string }>('/settings/test-gemini', { method: 'POST' }),
  integrationsStatus: () => request<any>('/integrations/status'),
};
