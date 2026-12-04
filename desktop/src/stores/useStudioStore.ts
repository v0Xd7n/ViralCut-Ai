import { create } from 'zustand';
import { api } from '../services/api';
import type {
  AnalysisJob,
  Clip,
  CreatorProfile,
  DashboardStats,
  DetectedMoment,
  EditingProject,
  ExportJob,
  NavSection,
  Project,
  SystemHealth,
  Video,
} from '../types';

interface StudioState {
  activeNav: NavSection;
  health: SystemHealth | null;
  stats: DashboardStats | null;
  projects: Project[];
  activeProjectId: string | null;
  videos: Video[];
  selectedVideoId: string | null;
  moments: DetectedMoment[];
  clips: Clip[];
  activeEditingProject: EditingProject | null;
  editingProjects: EditingProject[];
  exports: ExportJob[];
  profiles: CreatorProfile[];
  presets: Record<string, any> | null;
  activeJobs: Record<string, AnalysisJob>;
  importProgress: {
    status: string;
    percent: number;
    stage: string;
    detail?: string;
    source?: string;
  } | null;
  toast: { type: 'info' | 'success' | 'error'; message: string } | null;

  setActiveNav: (nav: NavSection) => void;
  setActiveProjectId: (id: string | null) => void;
  setSelectedVideoId: (id: string | null) => void;
  setActiveEditingProject: (ep: EditingProject | null) => void;
  setImportProgress: (p: StudioState['importProgress']) => void;
  showToast: (type: 'info' | 'success' | 'error', message: string) => void;
  clearToast: () => void;

  refreshAll: () => Promise<void>;
  refreshProjects: () => Promise<void>;
  refreshVideos: () => Promise<void>;
  refreshMoments: (videoId?: string) => Promise<void>;
  refreshClips: () => Promise<void>;
  refreshExports: () => Promise<void>;
  handleWsEvent: (event: string, data: any) => void;
}

export const useStudioStore = create<StudioState>((set, get) => ({
  activeNav: 'dashboard',
  health: null,
  stats: null,
  projects: [],
  activeProjectId: null,
  videos: [],
  selectedVideoId: null,
  moments: [],
  clips: [],
  activeEditingProject: null,
  editingProjects: [],
  exports: [],
  profiles: [],
  presets: null,
  activeJobs: {},
  importProgress: null,
  toast: null,

  setActiveNav: (activeNav) => set({ activeNav }),
  setActiveProjectId: (activeProjectId) => set({ activeProjectId }),
  setSelectedVideoId: (selectedVideoId) => set({ selectedVideoId }),
  setActiveEditingProject: (activeEditingProject) => set({ activeEditingProject }),
  setImportProgress: (importProgress) => set({ importProgress }),
  showToast: (type, message) => {
    set({ toast: { type, message } });
    setTimeout(() => {
      if (get().toast?.message === message) set({ toast: null });
    }, 4500);
  },
  clearToast: () => set({ toast: null }),

  refreshAll: async () => {
    try {
      const [health, stats, projects, videos, moments, clips, editingProjects, exports, profiles, presets] =
        await Promise.all([
          api.health(),
          api.dashboardStats(),
          api.listProjects(),
          api.listVideos(),
          api.listAllMoments(),
          api.listClips(),
          api.listEditingProjects(),
          api.listExports(),
          api.listProfiles(),
          api.presets(),
        ]);
      const curProjId = get().activeProjectId;
      const curVidId = get().selectedVideoId;
      const curEpId = get().activeEditingProject?.id;
      set({
        health,
        stats,
        projects,
        activeProjectId: projects.some((p) => p.id === curProjId) ? curProjId : projects[0]?.id || null,
        videos,
        selectedVideoId: videos.some((v) => v.id === curVidId) ? curVidId : videos[0]?.id || null,
        moments,
        clips,
        editingProjects,
        activeEditingProject: curEpId ? editingProjects.find((ep) => ep.id === curEpId) || null : null,
        exports,
        profiles,
        presets,
      });
    } catch (err) {
      console.error('Failed loading studio state', err);
    }
  },

  refreshProjects: async () => {
    const [projects, editingProjects, stats] = await Promise.all([
      api.listProjects(),
      api.listEditingProjects(),
      api.dashboardStats(),
    ]);
    const curProjId = get().activeProjectId;
    const curEpId = get().activeEditingProject?.id;
    set({
      projects,
      editingProjects,
      stats,
      activeProjectId: projects.some((p) => p.id === curProjId) ? curProjId : projects[0]?.id || null,
      activeEditingProject: curEpId ? editingProjects.find((ep) => ep.id === curEpId) || null : null,
    });
  },

  refreshVideos: async () => {
    const [videos, moments, clips, editingProjects, projects, stats] = await Promise.all([
      api.listVideos(),
      api.listAllMoments(),
      api.listClips(),
      api.listEditingProjects(),
      api.listProjects(),
      api.dashboardStats(),
    ]);
    const curVidId = get().selectedVideoId;
    const curEpId = get().activeEditingProject?.id;
    set({
      videos,
      moments,
      clips,
      editingProjects,
      projects,
      stats,
      selectedVideoId: videos.some((v) => v.id === curVidId) ? curVidId : videos[0]?.id || null,
      activeEditingProject: curEpId ? editingProjects.find((ep) => ep.id === curEpId) || null : null,
    });
  },

  refreshMoments: async (videoId) => {
    const moments = videoId ? await api.listVideoMoments(videoId) : await api.listAllMoments();
    set({ moments });
  },

  refreshClips: async () => {
    const [clips, editingProjects] = await Promise.all([api.listClips(), api.listEditingProjects()]);
    set({ clips, editingProjects });
  },

  refreshExports: async () => {
    const exports = await api.listExports();
    set({ exports });
  },

  handleWsEvent: (event, data) => {
    if (event === 'analysis_progress') {
      const cur = get().activeJobs[data.job_id] || ({} as AnalysisJob);
      const nextLogs = data.log ? [...(cur.logs || []), data.log].slice(-120) : cur.logs || [];
      set({
        activeJobs: {
          ...get().activeJobs,
          [data.job_id]: {
            ...cur,
            id: data.job_id,
            video_id: data.video_id,
            status: data.status,
            progress: data.progress ?? cur.progress ?? 0,
            current_stage: data.stage || cur.current_stage || '',
            elapsed_seconds: data.elapsed_seconds ?? cur.elapsed_seconds ?? 0,
            eta_seconds: data.eta_seconds !== undefined ? data.eta_seconds : cur.eta_seconds,
            logs: nextLogs,
          },
        },
      });
      if (data.status === 'completed') {
        get().refreshVideos();
        get().refreshMoments(data.video_id);
        get().showToast('success', `Analysis complete: ${data.moments_count ?? 0} viral moments detected!`);
      } else if (data.status === 'failed') {
        get().showToast('error', `Analysis failed: ${data.error || 'Unknown error'}`);
      }
    } else if (event === 'export_progress') {
      set({
        exports: get().exports.map((e) =>
          e.id === data.job_id
            ? {
                ...e,
                status: data.status,
                progress: data.progress ?? e.progress,
                render_speed: data.render_speed ?? e.render_speed,
                eta_seconds: data.eta_seconds ?? e.eta_seconds,
                error_message: data.error_message ?? e.error_message,
              }
            : e
        ),
      });
      if (data.status === 'completed') {
        get().showToast('success', 'Export rendering completed!');
      }
    } else if (event === 'import_progress') {
      set({
        importProgress: {
          status: data.status || 'downloading',
          percent: Number(data.percent ?? 0),
          stage: data.stage || 'Importing video...',
          detail: data.detail || '',
          source: data.source || '',
        },
      });
    }
  },
}));
