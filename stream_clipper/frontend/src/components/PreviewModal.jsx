import React, { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { X, Download, SlidersHorizontal, Copy, Check, Clock, Sparkles } from 'lucide-react';
import { cleanClipTitle } from '../constants';
import { apiUrl, copyToClipboard } from '../utils/api';

export function PreviewModal({
  clip,
  clipIndex = 0,
  jobId,
  canReedit = true,
  cacheBuster,
  onClose,
  onEdit,
}) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!clip) return undefined;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKey);
    };
  }, [clip, onClose]);

  const handleCopyCaption = async () => {
    if (!clip) return;
    const text = [clip.yt_title, clip.yt_description, clip.yt_tags]
      .filter(Boolean)
      .join('\n\n');
    try {
      await copyToClipboard(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // ignore
    }
  };

  return (
    <AnimatePresence>
      {clip && (
        <motion.div
          className="modal-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={`Preview ${cleanClipTitle(clip, clipIndex)}`}
            className="preview-modal"
            initial={{ opacity: 0, scale: 0.96, y: 10 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Left: 9:16 Video Player */}
            <div className="preview-video-pane">
              <video
                key={`${clip.file}-${cacheBuster || 0}`}
                src={apiUrl(`/files/${jobId}/${clip.file}${cacheBuster ? `?v=${cacheBuster}` : ''}`)}
                poster={
                  clip.thumb
                    ? apiUrl(`/files/${jobId}/${clip.thumb}${cacheBuster ? `?v=${cacheBuster}` : ''}`)
                    : undefined
                }
                controls
                autoPlay
                playsInline
              />
            </div>

            {/* Right: Clean Scrollable Details & Actions */}
            <div className="preview-details-pane">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
                <div>
                  <h2
                    style={{
                      margin: 0,
                      fontFamily: 'var(--font-display)',
                      fontSize: 19,
                      fontWeight: 700,
                      lineHeight: 1.25,
                    }}
                  >
                    {cleanClipTitle(clip, clipIndex)}
                  </h2>
                  <div className="clip-times" style={{ marginTop: 8 }}>
                    <Clock size={12.5} />
                    <span>
                      {clip.source_end_time
                        ? `${clip.source_time} – ${clip.source_end_time}`
                        : clip.source_time}
                    </span>
                    <span>&middot;</span>
                    <span>{clip.length}s</span>
                    {typeof clip.viral_rating === 'number' && (
                      <>
                        <span>&middot;</span>
                        <span style={{ color: 'var(--accent)', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                          <Sparkles size={11.5} /> {clip.viral_rating.toFixed(1)}/10
                        </span>
                      </>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  autoFocus
                  className="icon-btn"
                  aria-label="Close preview"
                  onClick={onClose}
                >
                  <X size={16} />
                </button>
              </div>

              <div
                style={{
                  padding: '12px 14px',
                  borderRadius: 12,
                  background: 'var(--surface-2)',
                  border: '1px solid var(--border)',
                  fontSize: 13.5,
                  color: 'var(--ink-2)',
                  lineHeight: 1.5,
                }}
              >
                {clip.why_interesting || 'Selected as a high-energy highlight from your video.'}
              </div>

              {clip.text && (
                <div>
                  <div className="field-label">Transcript excerpt</div>
                  <div
                    style={{
                      padding: '10px 12px',
                      borderRadius: 10,
                      background: 'var(--surface-2)',
                      border: '1px solid var(--border)',
                      fontSize: 13,
                      color: 'var(--ink-2)',
                      maxHeight: 130,
                      overflowY: 'auto',
                      lineHeight: 1.55,
                    }}
                  >
                    “{clip.text}”
                  </div>
                </div>
              )}

              <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 9 }}>
                <div style={{ display: 'flex', gap: 9 }}>
                  {canReedit && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ flex: 1 }}
                      onClick={() => {
                        onClose();
                        onEdit(clip);
                      }}
                    >
                      <SlidersHorizontal size={14.5} />
                      <span>Edit Clip</span>
                    </button>
                  )}
                  <a
                    href={apiUrl(`/files/${jobId}/${clip.file}?dl=1`)}
                    download
                    className="btn-primary"
                    style={{ flex: 1 }}
                  >
                    <Download size={14.5} />
                    <span>Download MP4</span>
                  </a>
                </div>

                {clip.yt_title && (
                  <button
                    type="button"
                    className="btn-ghost"
                    style={{ width: '100%' }}
                    onClick={handleCopyCaption}
                  >
                    {copied ? <Check size={14} color="var(--good)" /> : <Copy size={14} />}
                    <span>{copied ? 'Copied title, description & tags' : 'Copy ready-to-post title & tags'}</span>
                  </button>
                )}
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
