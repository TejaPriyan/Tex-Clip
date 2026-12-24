import React, { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  Link2,
  ClipboardPaste,
  Upload,
  ArrowRight,
  X,
  Loader2,
  AlertCircle,
  Clock,
  Film,
  ChevronRight,
  ChevronDown,
  LayoutTemplate,
  Type,
  SlidersHorizontal,
} from 'lucide-react';
import {
  FRAMING_OPTIONS,
  CAM_POSITIONS,
  CAPTION_STYLES,
  formatBytes,
  formatRelativeDate,
  resolvePalette,
} from '../constants';
import { apiUrl } from '../utils/api';

export function HomeHero({
  url,
  onUrlChange,
  probed,
  probing,
  error,
  uploadProgress,
  onPasteClick,
  onInspectUrl,
  onUploadFile,
  onAnalyze,
  onClearSource,
  prefs,
  onPrefsChange,
  fonts = [],
  onUploadFont,
  recentSessions = [],
  onOpenSession,
  onViewAllClips,
}) {
  const fileRef = useRef(null);
  const fontRef = useRef(null);
  const barRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  const [openMenu, setOpenMenu] = useState(''); // '' | 'format' | 'text' | 'clips'
  const [uploadingFont, setUploadingFont] = useState(false);

  useEffect(() => {
    if (!openMenu) return undefined;
    const onDocClick = (e) => {
      if (barRef.current && !barRef.current.contains(e.target)) setOpenMenu('');
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setOpenMenu('');
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [openMenu]);

  const handleDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    const file = [...(e.dataTransfer?.files || [])].find((f) =>
      /\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f.name)
    );
    if (file) onUploadFile(file);
  };

  const handleQuickFont = async (file) => {
    if (!file || !onUploadFont) return;
    setUploadingFont(true);
    try {
      const added = await onUploadFont(file);
      if (added?.name) onPrefsChange({ font: added.name });
    } finally {
      setUploadingFont(false);
    }
  };

  const currentFormat =
    FRAMING_OPTIONS.find((f) => f.id === prefs.layout)?.name || 'Auto Smart';
  const currentStyle =
    CAPTION_STYLES.find((s) => s.id === prefs.caption_style)?.name || 'Editorial Gold';
  const palette = resolvePalette(prefs.caption_style, prefs);

  return (
    <div className="wrap">
      <section className="hero-section">
        <motion.h1
          className="hero-heading"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
        >
          Turn Long Videos Into <span>Viral Moments.</span>
        </motion.h1>

        <motion.p
          className="hero-sub"
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35, delay: 0.06, ease: [0.16, 1, 0.3, 1] }}
        >
          Find the best moments in any YouTube video. Automatically create engaging short clips in seconds.
        </motion.p>

        {/* Main URL Intake + Compact Format & Text Quick Bar */}
        <motion.div
          className={`intake-box ${dragOver ? 'drag-over' : ''}`}
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.38, delay: 0.12, ease: [0.16, 1, 0.3, 1] }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
        >
          <form
            className="url-bar"
            onSubmit={(e) => {
              e.preventDefault();
              setOpenMenu('');
              onAnalyze();
            }}
          >
            <div className="url-input-wrap">
              <Link2 size={17} color="var(--ink-3)" style={{ flexShrink: 0 }} />
              <input
                id="youtube-url-input"
                name="videoUrl"
                type="text"
                className="url-input"
                aria-label="YouTube video URL"
                placeholder="Paste a YouTube link (e.g. youtube.com/watch?v=...)"
                value={url}
                onChange={(e) => onUrlChange(e.target.value)}
                onPaste={(e) => {
                  const pasted = (e.clipboardData || window.clipboardData)
                    .getData('text')
                    .trim();
                  if (/^https?:\/\//i.test(pasted)) {
                    setTimeout(() => onInspectUrl(pasted), 80);
                  }
                }}
              />
              {probing && <Loader2 size={15} className="spin" color="var(--ink-3)" />}
              {url ? (
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ padding: '5px 7px' }}
                  aria-label="Clear input"
                  onClick={onClearSource}
                >
                  <X size={15} />
                </button>
              ) : (
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ padding: '5px 9px', fontSize: 12.5 }}
                  onClick={onPasteClick}
                >
                  <ClipboardPaste size={14} />
                  <span>Paste</span>
                </button>
              )}
            </div>

            <motion.button
              type="submit"
              whileTap={{ scale: 0.985 }}
              className="btn-primary"
              disabled={Boolean(uploadProgress && uploadProgress.pct < 100)}
              style={{ minHeight: 48, padding: '0 22px' }}
            >
              <span>Analyze Video</span>
              <ArrowRight size={15.5} />
            </motion.button>
          </form>

          {/* Inspected Video Preview */}
          <AnimatePresence>
            {probed && (
              <motion.div
                initial={{ opacity: 0, y: -4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                className="video-preview-strip"
              >
                {probed.thumbnail && <img src={apiUrl(probed.thumbnail)} alt="" />}
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      fontWeight: 600,
                      fontSize: 13.5,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {probed.title || 'Ready to analyze'}
                  </div>
                  <div
                    style={{
                      fontSize: 12,
                      color: 'var(--ink-3)',
                      marginTop: 2,
                      display: 'flex',
                      flexWrap: 'wrap',
                      gap: 8,
                    }}
                  >
                    {probed.channel && <span>{probed.channel}</span>}
                    {probed.duration_fmt && (
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Clock size={11.5} /> {probed.duration_fmt}
                      </span>
                    )}
                    {probed.is_live && (
                      <span style={{ color: 'var(--accent)', fontWeight: 600 }}>Live video</span>
                    )}
                    {probed.size_bytes > 0 && <span>{formatBytes(probed.size_bytes)}</span>}
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Upload Progress Strip */}
          {uploadProgress && (
            <div style={{ marginTop: 10, padding: '8px 10px', borderRadius: 10, background: 'var(--surface-2)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }}>
                <span style={{ color: 'var(--ink-2)' }}>Uploading {uploadProgress.name}...</span>
                <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent)' }}>
                  {uploadProgress.pct}%
                </span>
              </div>
              <div className="prog-bar">
                <div className="prog-fill" style={{ width: `${uploadProgress.pct}%` }} />
              </div>
            </div>
          )}

          {/* Validation / Error Banner */}
          <AnimatePresence>
            {error && (
              <motion.div
                initial={{ opacity: 0, y: -4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="inline-error"
                role="alert"
              >
                <AlertCircle size={15} style={{ flexShrink: 0 }} />
                <span>{error}</span>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Compact 1-Line Pre-Analysis Bar: Format + Text & Font + Clips + Upload */}
          <div className="intake-footer" ref={barRef}>
            <div className="quick-bar">
              {/* 1. Video Format Popover */}
              <div className="quick-pill-wrap">
                <button
                  type="button"
                  className={`quick-pill ${openMenu === 'format' ? 'open' : ''}`}
                  aria-expanded={openMenu === 'format'}
                  onClick={() => setOpenMenu((m) => (m === 'format' ? '' : 'format'))}
                >
                  <LayoutTemplate size={13.5} color="var(--accent)" />
                  <span>
                    Format: <strong>{currentFormat}</strong>
                  </span>
                  <ChevronDown size={13} />
                </button>

                <AnimatePresence>
                  {openMenu === 'format' && (
                    <motion.div
                      className="quick-popover"
                      initial={{ opacity: 0, y: 6, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: 4, scale: 0.98 }}
                      transition={{ duration: 0.15 }}
                    >
                      <div style={{ fontWeight: 600, fontSize: 13 }}>Select 9:16 Video Format</div>
                      <div className="choice-grid-2">
                        {FRAMING_OPTIONS.map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            className={`choice-card ${prefs.layout === opt.id ? 'active' : ''}`}
                            style={{ padding: '9px 10px' }}
                            onClick={() => onPrefsChange({ layout: opt.id })}
                          >
                            <div style={{ fontSize: 12.5, fontWeight: 600 }}>{opt.name}</div>
                            <div style={{ fontSize: 11, color: 'var(--ink-3)', marginTop: 2 }}>
                              {opt.desc}
                            </div>
                          </button>
                        ))}
                      </div>

                      {prefs.layout === 'split' && (
                        <div>
                          <label className="field-label" htmlFor="home-cam-pos">
                            Facecam position
                          </label>
                          <select
                            id="home-cam-pos"
                            name="homeCamPos"
                            className="select"
                            value={prefs.cam_pos || 'auto'}
                            onChange={(e) => onPrefsChange({ cam_pos: e.target.value })}
                          >
                            {CAM_POSITIONS.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>

              {/* 2. Text, Font & Caption Style Popover */}
              <div className="quick-pill-wrap">
                <button
                  type="button"
                  className={`quick-pill ${openMenu === 'text' ? 'open' : ''}`}
                  aria-expanded={openMenu === 'text'}
                  onClick={() => setOpenMenu((m) => (m === 'text' ? '' : 'text'))}
                >
                  <Type size={13.5} color="var(--accent)" />
                  <span>
                    Text:{' '}
                    <strong>
                      {prefs.subtitles ? `${prefs.font} · ${currentStyle}` : 'Subtitles Off'}
                    </strong>
                  </span>
                  <ChevronDown size={13} />
                </button>

                <AnimatePresence>
                  {openMenu === 'text' && (
                    <motion.div
                      className="quick-popover"
                      style={{ width: 'min(390px, calc(100vw - 44px))' }}
                      initial={{ opacity: 0, y: 6, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: 4, scale: 0.98 }}
                      transition={{ duration: 0.15 }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                        }}
                      >
                        <span style={{ fontWeight: 600, fontSize: 13 }}>Text &amp; Caption Style</span>
                        <div
                          role="switch"
                          aria-checked={prefs.subtitles}
                          tabIndex={0}
                          className="toggle-row"
                          style={{ gap: 8 }}
                          onClick={() => onPrefsChange({ subtitles: !prefs.subtitles })}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              onPrefsChange({ subtitles: !prefs.subtitles });
                            }
                          }}
                        >
                          <span style={{ fontSize: 12, color: 'var(--ink-2)' }}>Subtitles</span>
                          <div className={`toggle-track ${prefs.subtitles ? 'on' : ''}`}>
                            <motion.div className="toggle-knob" layout />
                          </div>
                        </div>
                      </div>

                      {/* Mini Live Text Sample */}
                      <div
                        style={{
                          padding: '12px 10px',
                          borderRadius: 10,
                          background: '#09090b',
                          border: '1px solid var(--border)',
                          textAlign: 'center',
                        }}
                      >
                        <span
                          style={{
                            display: 'inline-block',
                            fontFamily: `"${prefs.font}", var(--font-display)`,
                            fontSize: 18,
                            fontWeight: 800,
                            padding: palette.boxed ? '3px 9px' : 0,
                            borderRadius: 6,
                            background: palette.boxed ? 'rgba(20,20,26,0.9)' : 'transparent',
                            color: palette.primary,
                            textShadow: palette.boxed ? 'none' : '0 2px 5px #000',
                          }}
                        >
                          {prefs.caption_caps ? 'THIS MOMENT ' : 'This moment '}
                          <span style={{ color: palette.active }}>
                            {prefs.caption_caps ? 'IS WILD!' : 'is wild!'}
                          </span>
                        </span>
                      </div>

                      <div className="choice-grid-2">
                        {CAPTION_STYLES.map((s) => (
                          <button
                            key={s.id}
                            type="button"
                            className={`choice-card ${prefs.caption_style === s.id ? 'active' : ''}`}
                            style={{ padding: '8px 10px' }}
                            onClick={() =>
                              onPrefsChange({
                                caption_style: s.id,
                                primary_color: '',
                                active_color: '',
                                hot_color: '',
                              })
                            }
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <span
                                style={{
                                  width: 10,
                                  height: 10,
                                  borderRadius: '50%',
                                  background: s.active,
                                  flexShrink: 0,
                                }}
                              />
                              <span style={{ fontSize: 12.5, fontWeight: 600 }}>{s.name}</span>
                            </div>
                          </button>
                        ))}
                      </div>

                      <div>
                        <label className="field-label" htmlFor="home-font-select">
                          Font family
                        </label>
                        <div style={{ display: 'flex', gap: 7 }}>
                          <select
                            id="home-font-select"
                            name="homeFont"
                            className="select"
                            value={prefs.font}
                            style={{ fontFamily: `"${prefs.font}", var(--font-sans)` }}
                            onChange={(e) => onPrefsChange({ font: e.target.value })}
                          >
                            {fonts.map((f) => (
                              <option key={`${f.name}-${f.file}`} value={f.name}>
                                {f.name}
                              </option>
                            ))}
                          </select>
                          <input
                            ref={fontRef}
                            id="home-font-upload"
                            name="homeFontUpload"
                            type="file"
                            aria-label="Upload custom font"
                            accept=".ttf,.otf"
                            style={{ display: 'none' }}
                            onChange={(e) => {
                              handleQuickFont(e.target.files?.[0]);
                              e.target.value = '';
                            }}
                          />
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ padding: '0 11px', fontSize: 12 }}
                            disabled={uploadingFont}
                            onClick={() => fontRef.current?.click()}
                            title="Upload .ttf or .otf font"
                          >
                            {uploadingFont ? <Loader2 size={13} className="spin" /> : <Upload size={13} />}
                            <span>.TTF</span>
                          </button>
                        </div>
                      </div>

                      <div>
                        <label className="field-label" htmlFor="home-story-text">
                          Custom headline (optional — blank auto-generates)
                        </label>
                        <input
                          id="home-story-text"
                          name="homeStoryText"
                          className="input"
                          maxLength={90}
                          value={prefs.story_text || ''}
                          onChange={(e) => onPrefsChange({ story_text: e.target.value })}
                          placeholder="e.g. Wait until the final second!"
                        />
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>

              {/* 3. Clips & Length Popover */}
              <div className="quick-pill-wrap">
                <button
                  type="button"
                  className={`quick-pill ${openMenu === 'clips' ? 'open' : ''}`}
                  aria-expanded={openMenu === 'clips'}
                  onClick={() => setOpenMenu((m) => (m === 'clips' ? '' : 'clips'))}
                >
                  <SlidersHorizontal size={13} color="var(--accent)" />
                  <span>
                    <strong>
                      {prefs.count} clips &middot; {prefs.length}s
                    </strong>
                  </span>
                  <ChevronDown size={13} />
                </button>

                <AnimatePresence>
                  {openMenu === 'clips' && (
                    <motion.div
                      className="quick-popover"
                      style={{ width: 260 }}
                      initial={{ opacity: 0, y: 6, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: 4, scale: 0.98 }}
                      transition={{ duration: 0.15 }}
                    >
                      <div>
                        <label className="field-label" htmlFor="home-clip-count">
                          Number of clips
                        </label>
                        <select
                          id="home-clip-count"
                          name="homeClipCount"
                          className="select"
                          value={prefs.count}
                          onChange={(e) => onPrefsChange({ count: Number(e.target.value) })}
                        >
                          <option value={3}>3 clips</option>
                          <option value={5}>5 clips (Recommended)</option>
                          <option value={8}>8 clips</option>
                        </select>
                      </div>
                      <div>
                        <label className="field-label" htmlFor="home-clip-len">
                          Target clip length
                        </label>
                        <select
                          id="home-clip-len"
                          name="homeClipLength"
                          className="select"
                          value={prefs.length}
                          onChange={(e) => onPrefsChange({ length: Number(e.target.value) })}
                        >
                          <option value={30}>30 seconds</option>
                          <option value={35}>35 seconds</option>
                          <option value={45}>45 seconds</option>
                          <option value={60}>60 seconds</option>
                        </select>
                      </div>
                      <div>
                        <label className="field-label" htmlFor="home-clip-lang">
                          Spoken language
                        </label>
                        <select
                          id="home-clip-lang"
                          name="homeClipLang"
                          className="select"
                          value={prefs.language || ''}
                          onChange={(e) => onPrefsChange({ language: e.target.value })}
                        >
                          <option value="">Auto-detect</option>
                          <option value="en">English</option>
                          <option value="te">Telugu</option>
                          <option value="hi">Hindi</option>
                          <option value="ta">Tamil</option>
                          <option value="es">Spanish</option>
                        </select>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            </div>

            {/* Optional File Upload */}
            <div>
              <input
                ref={fileRef}
                id="video-upload-input"
                name="videoFile"
                type="file"
                aria-label="Upload video file"
                accept="video/*,.mp4,.mov,.mkv,.webm,.avi"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onUploadFile(f);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                className="btn-ghost"
                style={{ fontSize: 12.5, color: 'var(--ink)' }}
                onClick={() => fileRef.current?.click()}
              >
                <Upload size={13.5} color="var(--accent)" />
                <span>Upload video</span>
              </button>
            </div>
          </div>
        </motion.div>

        <p className="hero-help">
          Works with YouTube videos, livestreams, and local MP4 / MOV / MKV files &middot; Customize any clip’s format, text, colors, and font before or after analysis.
        </p>

        {/* Simple 3-Step Overview */}
        <div className="steps-strip">
          <div className="step-card">
            <div className="step-num">01</div>
            <div className="step-title">Paste link &amp; pick format</div>
            <div className="step-desc">Drop any YouTube video or local file, and choose your layout and text style.</div>
          </div>
          <div className="step-card">
            <div className="step-num">02</div>
            <div className="step-title">Find the best moments</div>
            <div className="step-desc">Automatically detects peak reactions, hooks, and standout highlights.</div>
          </div>
          <div className="step-card">
            <div className="step-num">03</div>
            <div className="step-title">Customize &amp; download</div>
            <div className="step-desc">Fine-tune text, fonts, colors, framing, and trim with live preview before exporting.</div>
          </div>
        </div>
      </section>

      {/* Clean Recent Projects Row */}
      {recentSessions.length > 0 && (
        <section className="recent-wrap">
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
            }}
          >
            <h2
              style={{
                margin: 0,
                fontFamily: 'var(--font-display)',
                fontSize: 15,
                fontWeight: 600,
                color: 'var(--ink-2)',
              }}
            >
              Recent Projects
            </h2>
            <button
              type="button"
              className="btn-ghost"
              style={{ fontSize: 12.5 }}
              onClick={onViewAllClips}
            >
              <span>View all</span>
              <ChevronRight size={14} />
            </button>
          </div>

          <div className="recent-grid">
            {recentSessions.slice(0, 3).map((s) => (
              <button
                key={s.id}
                type="button"
                className="recent-card"
                onClick={() => onOpenSession(s.id)}
              >
                {s.preview_thumb ? (
                  <img src={apiUrl(s.preview_thumb)} alt="" className="recent-thumb" />
                ) : (
                  <div
                    className="recent-thumb"
                    style={{ display: 'grid', placeItems: 'center', color: 'var(--ink-3)' }}
                  >
                    <Film size={18} />
                  </div>
                )}
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      fontWeight: 600,
                      fontSize: 13.5,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {s.title}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--ink-3)', marginTop: 4 }}>
                    {s.clip_count} {s.clip_count === 1 ? 'clip' : 'clips'} &middot;{' '}
                    {formatRelativeDate(s.created_at)}
                  </div>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
