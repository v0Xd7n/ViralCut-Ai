import React, { useEffect, useState } from 'react';
import { Check, FolderPlus, HardDrive, KeyRound, Play, Plus, Save, Sparkles, Trash2, Users } from 'lucide-react';
import { api } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';

export const CreatorProfilesPage: React.FC = () => {
  const { profiles, refreshAll, showToast } = useStudioStore();
  const [name, setName] = useState('');
  const [creatorType, setCreatorType] = useState('streamer');
  const [editStyle, setEditStyle] = useState('aggressive');
  const [instructions, setInstructions] = useState('');

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    try {
      await api.createProfile({
        creator_name: name.trim(),
        creator_type: creatorType,
        preferences: { preferred_editing_style: editStyle, custom_instructions: instructions },
        category_weights: {},
        editing_presets: { style: editStyle },
      });
      setName('');
      setInstructions('');
      await refreshAll();
      showToast('success', 'Creator profile created');
    } catch (err: any) {
      showToast('error', err.message);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Creator AI Profiles</h1>
          <p className="page-subtitle">Configure reusable AI preferences, category weights, and editing styles per creator</p>
        </div>
      </div>

      <form onSubmit={handleCreate} className="card" style={{ marginBottom: 16, display: 'grid', gridTemplateColumns: '1fr 160px 160px 1fr auto', gap: 10, alignItems: 'end' }}>
        <div>
          <label className="label">Creator Name</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Gaming Streamer Alpha" />
        </div>
        <div>
          <label className="label">Type</label>
          <select className="select" value={creatorType} onChange={(e) => setCreatorType(e.target.value)}>
            <option value="streamer">Streamer</option>
            <option value="podcast">Podcast</option>
            <option value="gaming">Gaming</option>
            <option value="educational">Educational</option>
          </select>
        </div>
        <div>
          <label className="label">Default Style</label>
          <select className="select" value={editStyle} onChange={(e) => setEditStyle(e.target.value)}>
            <option value="clean">Clean</option>
            <option value="normal">Normal</option>
            <option value="aggressive">Aggressive</option>
            <option value="cinematic">Cinematic</option>
          </select>
        </div>
        <div>
          <label className="label">Analysis Instructions</label>
          <input className="input" value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="Prioritize comedic timing..." />
        </div>
        <button className="btn btn-primary" type="submit"><Plus size={14} /> Add Profile</button>
      </form>

      <div className="grid-3">
        {profiles.map((p) => (
          <div key={p.id} className="card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700 }}>
                <Users size={15} color="#818cf8" /> {p.creator_name}
              </div>
              <button className="btn btn-sm btn-danger" onClick={() => api.deleteProfile(p.id).then(refreshAll)}>
                <Trash2 size={12} />
              </button>
            </div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
              <span className="badge badge-accent">{p.creator_type}</span>
              <span className="badge">{p.preferences?.preferred_editing_style || 'normal'}</span>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {p.preferences?.custom_instructions || 'Standard creator detection settings.'}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
};

export const ProjectHistoryPage: React.FC = () => {
  const {
    projects,
    activeProjectId,
    setActiveProjectId,
    editingProjects,
    setActiveEditingProject,
    setActiveNav,
    refreshProjects,
    refreshAll,
    showToast,
  } = useStudioStore();
  const [newName, setNewName] = useState('');
  const [busy, setBusy] = useState(false);
  const [searchEdit, setSearchEdit] = useState('');
  const [storage, setStorage] = useState<{
    projects_mb: number;
    clips_mb: number;
    cache_mb: number;
    thumbnails_mb: number;
    total_mb: number;
  } | null>(null);

  const loadStorage = () => {
    api.getProjectStorageSummary().then(setStorage).catch(() => {});
  };

  useEffect(() => {
    refreshProjects().catch(() => {});
    loadStorage();
  }, []);

  const filteredEdits = searchEdit.trim()
    ? editingProjects.filter((ep) => ep.title.toLowerCase().includes(searchEdit.trim().toLowerCase()))
    : editingProjects;

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim() || busy) return;
    setBusy(true);
    try {
      const created = await api.createProject({ name: newName.trim() });
      setNewName('');
      setActiveProjectId(created.id);
      await refreshProjects();
      showToast('success', `Created & switched to "${created.name}"`);
    } catch (err: any) {
      showToast('error', err.message || 'Failed to create project');
    } finally {
      setBusy(false);
    }
  };

  const handleCleanupStorage = async () => {
    setBusy(true);
    try {
      const res = await api.cleanupProjectStorage();
      setStorage(res.storage);
      await refreshProjects();
      showToast('success', `Cleaned ${res.deleted_files} old files (${res.freed_mb} MB freed)`);
    } catch (err: any) {
      showToast('error', err.message || 'Cleanup failed');
    } finally {
      setBusy(false);
    }
  };

  const handleClearOldSessions = async () => {
    if (!editingProjects.length) return;
    setBusy(true);
    try {
      await Promise.all(editingProjects.map((ep) => api.deleteEditingProject(ep.id).catch(() => null)));
      await refreshProjects();
      showToast('info', 'Cleared saved clip edit history');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Projects & History</h1>
          <p className="page-subtitle">Simple workspace manager, quick clip resume, and one-click storage cleanup</p>
        </div>
        <form onSubmit={handleCreateProject} style={{ display: 'flex', gap: 8 }}>
          <input
            className="input"
            style={{ width: 220 }}
            placeholder="New project name..."
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={busy || !newName.trim()}>
            <FolderPlus size={14} /> New Project
          </button>
        </form>
      </div>

      {/* Fast Storage & Leftover Cleanup Bar */}
      <div
        className="card"
        style={{
          marginBottom: 16,
          display: 'flex',
          flexWrap: 'wrap',
          gap: 12,
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <HardDrive size={18} color="#818cf8" />
          <div>
            <div style={{ fontWeight: 600, fontSize: 13 }}>
              App Storage: {storage ? `${storage.total_mb} MB` : 'Checking...'}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
              {storage
                ? `Downloads: ${storage.projects_mb} MB • Clips: ${storage.clips_mb} MB • Temp Cache: ${storage.cache_mb} MB`
                : 'Removes leftover files from deleted videos without touching your original PC folders.'}
            </div>
          </div>
        </div>
        <button className="btn btn-sm" onClick={handleCleanupStorage} disabled={busy}>
          <Sparkles size={13} /> Clean Unused Files & Cache
        </button>
      </div>

      <div className="grid-2">
        {/* Workspaces */}
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600 }}>Projects ({projects.length})</h3>
            <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>Pick which project is active</span>
          </div>
          {projects.length === 0 ? (
            <p style={{ color: 'var(--text-muted)', fontSize: 12.5 }}>
              No projects yet. Create one above to get started cleanly.
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {projects.map((p) => {
                const isActive = p.id === activeProjectId;
                return (
                  <div
                    key={p.id}
                    style={{
                      padding: 10,
                      background: 'var(--bg-elevated)',
                      borderRadius: 8,
                      border: isActive ? '1px solid var(--accent-primary)' : '1px solid var(--border-subtle)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 8,
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.name}</span>
                        {isActive && <span className="badge badge-success">Active</span>}
                      </div>
                      <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                        {p.video_count} videos • {p.clip_count} clips • {new Date(p.updated_at).toLocaleDateString()}
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                      {!isActive && (
                        <button
                          className="btn btn-sm"
                          onClick={() => {
                            setActiveProjectId(p.id);
                            showToast('info', `Switched to "${p.name}"`);
                          }}
                        >
                          <Check size={12} /> Use
                        </button>
                      )}
                      <button
                        className="btn btn-sm btn-danger"
                        title="Delete project"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            await api.deleteProject(p.id);
                            await refreshAll();
                            loadStorage();
                            showToast('info', 'Project deleted (external files kept)');
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Saved Clip Edits */}
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10, gap: 8 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600 }}>Recent Clip Edits ({editingProjects.length})</h3>
            {editingProjects.length > 0 && (
              <button className="btn btn-sm btn-danger" onClick={handleClearOldSessions} disabled={busy}>
                <Trash2 size={12} /> Clear All
              </button>
            )}
          </div>
          {editingProjects.length > 3 && (
            <input
              className="input"
              style={{ marginBottom: 10, padding: '6px 10px', fontSize: 12 }}
              placeholder="Search clip edits..."
              value={searchEdit}
              onChange={(e) => setSearchEdit(e.target.value)}
            />
          )}
          {filteredEdits.length === 0 ? (
            <div style={{ padding: '18px 8px', textAlign: 'center', color: 'var(--text-muted)', fontSize: 12.5 }}>
              {editingProjects.length === 0
                ? 'No saved clip edits yet. Import a video and open any clip to start editing.'
                : 'No clip edits match your search.'}
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 420, overflowY: 'auto' }}>
              {filteredEdits.map((ep) => (
                <div
                  key={ep.id}
                  style={{
                    padding: 10,
                    background: 'var(--bg-elevated)',
                    borderRadius: 8,
                    border: '1px solid var(--border-subtle)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 8,
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {ep.title}
                    </div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                      Saved {new Date(ep.updated_at).toLocaleString()}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={() => {
                        setActiveEditingProject(ep);
                        setActiveNav('editor');
                      }}
                    >
                      <Play size={12} /> Open
                    </button>
                    <button
                      className="btn btn-sm btn-danger"
                      title="Delete edit history entry"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.deleteEditingProject(ep.id);
                          await refreshProjects();
                          showToast('info', 'Removed edit entry');
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export const SettingsPage: React.FC = () => {
  const { showToast, health, refreshAll } = useStudioStore();
  const [cfg, setCfg] = useState<any>(null);
  const [integrations, setIntegrations] = useState<any>(null);
  const [openaiKey, setOpenaiKey] = useState('');
  const [geminiKey, setGeminiKey] = useState('');
  const [twitchId, setTwitchId] = useState('');
  const [twitchSecret, setTwitchSecret] = useState('');

  useEffect(() => {
    api.getSettings().then(setCfg).catch(() => {});
    api.integrationsStatus().then(setIntegrations).catch(() => {});
  }, []);

  if (!cfg) return <div className="card">Loading settings...</div>;

  const handleSave = async () => {
    const secrets: Record<string, string> = {};
    if (openaiKey.trim()) secrets.openai_api_key = openaiKey.trim();
    if (geminiKey.trim()) secrets.gemini_api_key = geminiKey.trim();
    if (twitchId.trim()) secrets.twitch_client_id = twitchId.trim();
    if (twitchSecret.trim()) secrets.twitch_client_secret = twitchSecret.trim();

    const updated = await api.updateSettings({
      ai_routing_mode: cfg.ai_routing_mode,
      cloud_upload_consent: cfg.cloud_upload_consent,
      prefer_cuda: cfg.prefer_cuda,
      max_vram_usage_ratio: cfg.max_vram_usage_ratio,
      whisper_model_size: cfg.whisper_model_size,
      default_aspect_ratio: cfg.default_aspect_ratio,
      default_export_quality: cfg.default_export_quality,
      secrets,
    });
    setCfg(updated);
    setOpenaiKey('');
    setGeminiKey('');
    await refreshAll();
    showToast('success', 'Settings saved securely (API keys encrypted at rest)');
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Studio Settings</h1>
          <p className="page-subtitle">Hybrid AI routing, encrypted credentials, GPU/CUDA memory caps, and storage cache</p>
        </div>
        <button className="btn btn-primary" onClick={handleSave}>
          <Save size={14} /> Save Settings
        </button>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>Hybrid AI Routing & Privacy</h3>
          <div style={{ marginBottom: 10 }}>
            <label className="label">AI Execution Mode</label>
            <select className="select" value={cfg.ai_routing_mode} onChange={(e) => setCfg({ ...cfg, ai_routing_mode: e.target.value })}>
              <option value="local_only">Local Only (100% Offline)</option>
              <option value="hybrid_auto">Hybrid Automatic (Local + Cloud Reasoning)</option>
              <option value="cloud_only">Cloud Only (When Authorized)</option>
            </select>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14, fontSize: 12 }}>
            <input type="checkbox" checked={cfg.cloud_upload_consent} onChange={(e) => setCfg({ ...cfg, cloud_upload_consent: e.target.checked })} />
            I explicitly consent to sending transcript excerpts to configured Cloud AI providers
          </label>

          <h4 style={{ fontSize: 13, fontWeight: 600, marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
            <KeyRound size={14} /> Encrypted API Keys (Never exposed in logs)
          </h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div>
              <label className="label">OpenAI API Key {cfg.secrets_masked?.openai_api_key ? `(${cfg.secrets_masked.openai_api_key})` : '(Not set)'}</label>
              <input className="input" type="password" placeholder="Enter new OpenAI key to update..." value={openaiKey} onChange={(e) => setOpenaiKey(e.target.value)} />
            </div>
            <div>
              <label className="label">Gemini API Key {cfg.secrets_masked?.gemini_api_key ? `(${cfg.secrets_masked.gemini_api_key})` : '(Not set)'}</label>
              <div style={{ display: 'flex', gap: 8 }}>
                <input className="input" type="password" placeholder="Enter new Gemini key to update..." value={geminiKey} onChange={(e) => setGeminiKey(e.target.value)} />
                <button
                  className="btn btn-sm"
                  type="button"
                  onClick={async () => {
                    try {
                      if (geminiKey.trim()) await handleSave();
                      const res = await api.testGeminiKey();
                      showToast('success', `Gemini verified (${res.model})!`);
                    } catch (err: any) {
                      showToast('error', err.message || 'Gemini test failed');
                    }
                  }}
                >
                  Test Gemini
                </button>
              </div>
            </div>
            <div>
              <label className="label">Twitch Client ID {cfg.secrets_masked?.twitch_client_id ? `(${cfg.secrets_masked.twitch_client_id})` : '(Not set)'}</label>
              <input className="input" placeholder="Twitch Client ID..." value={twitchId} onChange={(e) => setTwitchId(e.target.value)} />
            </div>
            <div>
              <label className="label">Twitch Client Secret {cfg.secrets_masked?.twitch_client_secret ? `(${cfg.secrets_masked.twitch_client_secret})` : '(Not set)'}</label>
              <input className="input" type="password" placeholder="Twitch Client Secret..." value={twitchSecret} onChange={(e) => setTwitchSecret(e.target.value)} />
            </div>
          </div>
        </div>

        <div className="card">
          <h3 style={{ fontSize: 14, fontWeight: 600, marginBottom: 12 }}>GPU, Whisper Model & Cache</h3>
          <div style={{ padding: 10, background: 'var(--bg-elevated)', borderRadius: 7, marginBottom: 12, fontSize: 12 }}>
            <div><strong>Detected GPU:</strong> {health?.gpu?.device_name || 'CPU'}</div>
            <div><strong>CUDA Available:</strong> {health?.gpu?.cuda_available ? 'Yes' : 'No (CPU fallback)'}</div>
            <div><strong>VRAM:</strong> {health?.gpu?.free_vram_mb ?? 0} MB free / {health?.gpu?.total_vram_mb ?? 0} MB</div>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10, fontSize: 12 }}>
            <input type="checkbox" checked={cfg.prefer_cuda} onChange={(e) => setCfg({ ...cfg, prefer_cuda: e.target.checked })} />
            Prefer NVIDIA CUDA acceleration with automatic CPU fallback
          </label>
          <div style={{ marginBottom: 10 }}>
            <label className="label">Whisper Model Size</label>
            <select className="select" value={cfg.whisper_model_size} onChange={(e) => setCfg({ ...cfg, whisper_model_size: e.target.value })}>
              <option value="tiny">tiny (~450 MB VRAM, fastest)</option>
              <option value="base">base (~700 MB VRAM, balanced)</option>
              <option value="small">small (~1.4 GB VRAM, high accuracy)</option>
              <option value="medium">medium (~2.8 GB VRAM, heavy)</option>
            </select>
          </div>
          <div style={{ marginBottom: 14 }}>
            <label className="label">Storage Directory: {cfg.storage_dir}</label>
            <button
              className="btn btn-sm"
              onClick={async () => {
                const res = await api.clearCache();
                showToast('info', `Cleared ${res.cleared_items} temporary cache item(s)`);
              }}
            >
              Clear Temporary Render & Audio Cache
            </button>
          </div>
          {integrations && (
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
              <div><strong>YouTube:</strong> Ready (oEmbed + authorized fetch)</div>
              <div><strong>Twitch:</strong> {integrations.twitch?.configured ? 'Configured' : 'Requires Client ID & Secret'}</div>
              <div><strong>Kick:</strong> {integrations.kick?.compatibility_note}</div>
              <div><strong>Google Drive:</strong> {integrations.google_drive?.connected ? 'Connected' : 'Disconnected'}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
