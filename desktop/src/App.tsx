import React, { useEffect } from 'react';
import {
  Download,
  Film,
  Flame,
  FolderClock,
  Image as ImageIcon,
  LayoutDashboard,
  Music,
  Scissors,
  Settings,
  Sparkles,
  Upload,
  Users,
} from 'lucide-react';
import { api, getBaseUrl, initApiBase } from './services/api';
import { useStudioStore } from './stores/useStudioStore';
import type { NavSection } from './types';
import { DashboardPage } from './pages/DashboardPage';
import { ImportCenterPage } from './pages/ImportCenterPage';
import { VideoLibraryPage } from './pages/VideoLibraryPage';
import { AIAnalyzerPage } from './pages/AIAnalyzerPage';
import { DetectedMomentsPage } from './pages/DetectedMomentsPage';
import { ClipEditorPage } from './pages/ClipEditorPage';
import { AssetsLibraryPage } from './pages/AssetsLibraryPage';
import { ExportCenterPage } from './pages/ExportCenterPage';
import { CreatorProfilesPage, ProjectHistoryPage, SettingsPage } from './pages/ProfilesHistorySettingsPages';

const NAV_ITEMS: Array<{ id: NavSection; label: string; icon: React.ComponentType<any> }> = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'library', label: 'Video Library', icon: Film },
  { id: 'import', label: 'Import Center', icon: Upload },
  { id: 'analyzer', label: 'AI Analyzer', icon: Sparkles },
  { id: 'moments', label: 'Detected Moments', icon: Flame },
  { id: 'editor', label: 'Clip Editor', icon: Scissors },
  { id: 'music', label: 'Music Library', icon: Music },
  { id: 'memes', label: 'Meme Library', icon: ImageIcon },
  { id: 'export', label: 'Export Center', icon: Download },
  { id: 'profiles', label: 'Creator Profiles', icon: Users },
  { id: 'history', label: 'Project History', icon: FolderClock },
  { id: 'settings', label: 'Settings', icon: Settings },
];

export const App: React.FC = () => {
  const { activeNav, setActiveNav, refreshAll, handleWsEvent, health, toast, clearToast, projects, activeProjectId, setActiveProjectId } =
    useStudioStore();

  useEffect(() => {
    let ws: WebSocket | null = null;
    let alive = true;

    const boot = async () => {
      await initApiBase();
      // Retry initial health check briefly while Python sidecar boots
      for (let i = 0; i < 12 && alive; i++) {
        try {
          await api.health();
          break;
        } catch {
          await new Promise((r) => setTimeout(r, 500));
        }
      }
      if (!alive) return;
      await refreshAll();

      const wsUrl = getBaseUrl().replace(/^http/, 'ws') + '/ws/jobs';
      ws = new WebSocket(wsUrl);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          handleWsEvent(msg.event, msg.data);
        } catch {
          // ignore malformed ws frame
        }
      };
    };

    boot();
    return () => {
      alive = false;
      if (ws) ws.close();
    };
  }, []);

  const renderPage = () => {
    switch (activeNav) {
      case 'dashboard':
        return <DashboardPage />;
      case 'library':
        return <VideoLibraryPage />;
      case 'import':
        return <ImportCenterPage />;
      case 'analyzer':
        return <AIAnalyzerPage />;
      case 'moments':
        return <DetectedMomentsPage />;
      case 'editor':
        return <ClipEditorPage />;
      case 'music':
        return <AssetsLibraryPage mode="music" />;
      case 'memes':
        return <AssetsLibraryPage mode="meme" />;
      case 'export':
        return <ExportCenterPage />;
      case 'profiles':
        return <CreatorProfilesPage />;
      case 'history':
        return <ProjectHistoryPage />;
      case 'settings':
        return <SettingsPage />;
    }
  };

  return (
    <div className="app-shell">
      {/* Topbar */}
      <header className="topbar">
        <div className="brand">
          <div className="brand-badge">V</div>
          <span>ViralCut AI</span>
          <span className="badge">Studio v1.0</span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <select
            className="select"
            style={{ width: 210, padding: '4px 8px', fontSize: 12 }}
            value={activeProjectId || ''}
            onChange={(e) => setActiveProjectId(e.target.value)}
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <span className={`badge ${health?.gpu?.cuda_available ? 'badge-success' : ''}`}>
            {health?.gpu?.cuda_available ? `CUDA: ${health.gpu.device_name}` : 'CPU Mode'}
          </span>
        </div>
      </header>

      {/* Sidebar */}
      <aside className="sidebar">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              className={`nav-item ${activeNav === item.id ? 'active' : ''}`}
              onClick={() => setActiveNav(item.id)}
            >
              <Icon size={15} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </aside>

      {/* Main Workspace */}
      <main className={`main-content ${activeNav === 'editor' ? 'editor-mode' : ''}`}>
        {renderPage()}
      </main>

      {toast && (
        <div className="toast" onClick={clearToast} style={{ borderColor: toast.type === 'error' ? '#ef4444' : toast.type === 'success' ? '#22c55e' : '#6366f1' }}>
          {toast.message}
        </div>
      )}
    </div>
  );
};
