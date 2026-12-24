import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Film, Play, Trash2, Plus, Sparkles } from 'lucide-react';
import { formatRelativeDate } from '../constants';
import { apiUrl } from '../utils/api';

export function MyClips({ sessions = [], onOpenSession, onDeleteSession, onNewVideo }) {
  const [confirmId, setConfirmId] = useState('');

  return (
    <div className="wrap" style={{ paddingBottom: 56 }}>
      <div className="section-bar">
        <div>
          <h1 className="section-title">My Clips</h1>
          <p className="section-sub">
            {sessions.length}{' '}
            {sessions.length === 1 ? 'saved project' : 'saved projects'} on this computer
          </p>
        </div>

        <button type="button" className="btn-primary" onClick={onNewVideo}>
          <Plus size={15} />
          <span>New Video</span>
        </button>
      </div>

      {sessions.length === 0 ? (
        <div
          style={{
            marginTop: 40,
            padding: '56px 24px',
            borderRadius: 18,
            background: 'var(--surface)',
            border: '1px solid var(--border)',
            textAlign: 'center',
          }}
        >
          <Film size={28} color="var(--ink-3)" style={{ marginBottom: 12 }} />
          <h2 style={{ margin: 0, fontFamily: 'var(--font-display)', fontSize: 18 }}>
            No clips yet
          </h2>
          <p style={{ color: 'var(--ink-2)', maxWidth: 400, margin: '8px auto 20px', fontSize: 14 }}>
            Paste any YouTube link or upload a video in Studio to automatically find and create short vertical clips.
          </p>
          <button type="button" className="btn-primary" onClick={onNewVideo}>
            Analyze Your First Video
          </button>
        </div>
      ) : (
        <div className="vault-grid">
          {sessions.map((s, idx) => (
            <motion.article
              key={s.id}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.25, delay: Math.min(idx * 0.04, 0.2) }}
              className="vault-card"
            >
              <div style={{ position: 'relative', cursor: 'pointer' }} onClick={() => onOpenSession(s.id)}>
                {s.preview_thumb ? (
                  <img src={apiUrl(s.preview_thumb)} alt={s.title} className="vault-thumb" />
                ) : (
                  <div
                    className="vault-thumb"
                    style={{ display: 'grid', placeItems: 'center', color: 'var(--ink-3)' }}
                  >
                    <Film size={24} />
                  </div>
                )}
                <span className="badge-tl">
                  {s.clip_count} {s.clip_count === 1 ? 'clip' : 'clips'}
                </span>
                {typeof s.top_viral_rating === 'number' && (
                  <span className="badge-score">
                    <Sparkles size={11} /> {s.top_viral_rating.toFixed(1)}/10
                  </span>
                )}
              </div>

              <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 10, flex: 1 }}>
                <div style={{ fontWeight: 600, fontSize: 15, lineHeight: 1.3 }}>
                  {s.title}
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--ink-3)' }}>
                  {formatRelativeDate(s.created_at)}
                </div>

                <div style={{ display: 'flex', gap: 8, marginTop: 'auto', paddingTop: 6 }}>
                  <button
                    type="button"
                    className="btn-primary"
                    style={{ flex: 1, padding: '8px 12px', fontSize: 13 }}
                    onClick={() => onOpenSession(s.id)}
                  >
                    <Play size={13.5} />
                    <span>Open Clips</span>
                  </button>

                  {confirmId === s.id ? (
                    <button
                      type="button"
                      className="btn-secondary danger"
                      style={{ padding: '8px 11px', fontSize: 12.5, color: 'var(--danger)' }}
                      onClick={() => {
                        setConfirmId('');
                        onDeleteSession(s.id);
                      }}
                    >
                      Confirm
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={`Delete ${s.title}`}
                      title="Delete project"
                      onClick={() => setConfirmId(s.id)}
                    >
                      <Trash2 size={14.5} />
                    </button>
                  )}
                </div>
              </div>
            </motion.article>
          ))}
        </div>
      )}
    </div>
  );
}
