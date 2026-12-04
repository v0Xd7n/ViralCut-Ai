import React, { useEffect, useState } from 'react';
import { Globe, Music, Image as ImageIcon, Trash2, Upload } from 'lucide-react';
import { api, apiUrl } from '../services/api';
import { useStudioStore } from '../stores/useStudioStore';
import type { MediaAsset } from '../types';

interface Props {
  mode: 'music' | 'meme';
}

export const AssetsLibraryPage: React.FC<Props> = ({ mode }) => {
  const { showToast } = useStudioStore();
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [name, setName] = useState('');
  const [category, setCategory] = useState(mode === 'music' ? 'motivation' : 'shocked_reactions');
  const [mood, setMood] = useState(mode === 'music' ? 'inspirational' : 'shock');
  const [licenseType, setLicenseType] = useState('Royalty-Free / Creator Owned');
  const [file, setFile] = useState<File | null>(null);
  const [ytMusicUrl, setYtMusicUrl] = useState('');
  const [downloadingUrl, setDownloadingUrl] = useState(false);

  const load = async () => {
    const items = await api.listAssets(mode === 'music' ? 'music' : undefined);
    setAssets(mode === 'music' ? items : items.filter((a) => a.asset_type === 'meme' || a.asset_type === 'sfx'));
  };

  useEffect(() => {
    load();
  }, [mode]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('asset_type', mode === 'music' ? 'music' : file.type.startsWith('audio/') ? 'sfx' : 'meme');
    fd.append('name', name || file.name);
    fd.append('category', category);
    fd.append('mood', mood);
    fd.append('license_type', licenseType);
    await api.uploadAsset(fd);
    setFile(null);
    setName('');
    await load();
    showToast('success', 'Asset uploaded with license metadata');
  };

  const handleDownloadYtMusic = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ytMusicUrl.trim()) return;
    setDownloadingUrl(true);
    try {
      const asset = await api.importMusicUrl({
        url: ytMusicUrl.trim(),
        category,
        mood,
      });
      setYtMusicUrl('');
      await load();
      showToast('success', `Downloaded "${asset.name}" to Music Library!`);
    } catch (err: any) {
      showToast('error', err.message || 'Download failed');
    } finally {
      setDownloadingUrl(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">{mode === 'music' ? 'Smart Music Library' : 'Meme, GIF & SFX Library'}</h1>
          <p className="page-subtitle">
            {mode === 'music'
              ? 'Licensed & royalty-free instrumental beds matched by mood and speech ducking'
              : 'Reaction overlays, GIFs, PNGs, and comedic SFX with source & usage tracking'}
          </p>
        </div>
      </div>

      {mode === 'music' && (
        <form onSubmit={handleDownloadYtMusic} className="card" style={{ marginBottom: 14, display: 'flex', gap: 10, alignItems: 'flex-end' }}>
          <div style={{ flex: 1 }}>
            <label className="label">Download Background Music from YouTube / YT Music URL</label>
            <input
              className="input"
              placeholder="Paste YouTube or music.youtube.com track URL..."
              value={ytMusicUrl}
              onChange={(e) => setYtMusicUrl(e.target.value)}
            />
          </div>
          <button className="btn btn-primary" type="submit" disabled={downloadingUrl || !ytMusicUrl.trim()}>
            <Globe size={14} /> {downloadingUrl ? 'Downloading MP3...' : 'Download Track'}
          </button>
        </form>
      )}

      <form onSubmit={handleUpload} className="card" style={{ marginBottom: 16, display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'flex-end' }}>
        <div style={{ flex: '1 1 180px' }}>
          <label className="label">Upload Local Asset File</label>
          <input type="file" className="input" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </div>
        <div style={{ flex: '1 1 160px' }}>
          <label className="label">Title</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Track or meme title" />
        </div>
        <div style={{ width: 150 }}>
          <label className="label">Category</label>
          <input className="input" value={category} onChange={(e) => setCategory(e.target.value)} />
        </div>
        <div style={{ width: 130 }}>
          <label className="label">Mood</label>
          <input className="input" value={mood} onChange={(e) => setMood(e.target.value)} />
        </div>
        <div style={{ flex: '1 1 170px' }}>
          <label className="label">License Terms</label>
          <input className="input" value={licenseType} onChange={(e) => setLicenseType(e.target.value)} />
        </div>
        <button className="btn btn-primary" type="submit" disabled={!file}>
          <Upload size={14} /> Upload
        </button>
      </form>

      <div className="grid-3">
        {assets.map((a) => (
          <div key={a.id} className="card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600 }}>
                {a.asset_type === 'music' || a.asset_type === 'sfx' ? <Music size={15} color="#818cf8" /> : <ImageIcon size={15} color="#22c55e" />}
                {a.name}
              </div>
              <button className="btn btn-sm btn-danger" onClick={() => api.deleteAsset(a.id).then(load)}>
                <Trash2 size={12} />
              </button>
            </div>

            {a.asset_type === 'meme' ? (
              <img
                src={apiUrl(`/assets/${a.id}/file`)}
                alt={a.name}
                style={{ width: '100%', height: 110, objectFit: 'contain', background: '#06080d', borderRadius: 6, marginBottom: 8 }}
              />
            ) : (
              <audio controls src={apiUrl(`/assets/${a.id}/file`)} style={{ width: '100%', height: 34, marginBottom: 8 }} />
            )}

            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
              <span className="badge badge-accent">{a.asset_type}</span>
              <span className="badge">{a.mood || a.category}</span>
              {a.bpm && <span className="badge">{a.bpm} BPM</span>}
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              License: {a.license_information?.license_type || a.source}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
