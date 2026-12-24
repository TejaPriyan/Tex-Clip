import React, { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  ArrowLeft,
  Download,
  Check,
  Loader2,
  Upload,
  ChevronDown,
  AlertCircle,
  Scissors,
  Eye,
  RotateCcw,
} from 'lucide-react';
import {
  CAPTION_STYLES,
  FRAMING_OPTIONS,
  CAM_POSITIONS,
  CAPTION_POSITIONS,
  HEADLINE_POSITIONS,
  CAPTION_ANIMS,
  cleanClipTitle,
  resolvePalette,
} from '../constants';
import { apiUrl } from '../utils/api';

export function ClipEditor({
  clip,
  jobId,
  fonts = [],
  bgmTracks = [],
  cacheBuster,
  onBack,
  onSave,
  onUploadFont,
}) {
  const fontInputRef = useRef(null);
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [uploadingFont, setUploadingFont] = useState(false);
  const [showMore, setShowMore] = useState(false);
  const [showLiveOverlay, setShowLiveOverlay] = useState(false);
  const [err, setErr] = useState('');
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (!clip) return;
    const rawLay = clip.layout || 'auto';
    let baseLay = rawLay;
    let camPos = 'auto';
    if (rawLay.startsWith('split-')) {
      baseLay = 'split';
      camPos = rawLay.slice('split-'.length);
    } else if (rawLay.startsWith('pip-')) {
      baseLay = 'split';
      camPos = rawLay.slice('pip-'.length);
    }
    setForm({
      story_text: clip.story_text || '',
      story_pos: clip.story_pos || 'auto',
      with_subs: clip.with_subs !== false && clip.captions !== false,
      caption_style: CAPTION_STYLES.some((s) => s.id === clip.caption_style)
        ? clip.caption_style
        : 'editorial',
      font: clip.font || 'Montserrat',
      layout: FRAMING_OPTIONS.some((f) => f.id === baseLay) ? baseLay : 'auto',
      cam_pos: CAM_POSITIONS.some((c) => c.id === camPos) ? camPos : 'auto',
      primary_color: clip.primary_color || '',
      active_color: clip.active_color || '',
      hot_color: clip.hot_color || '',
      caption_y: clip.caption_y || 480,
      caption_caps: clip.caption_caps !== false,
      trim_start_delta: 0,
      trim_end_delta: 0,
      hook: clip.hook || '',
      font_size: clip.font_size || 84,
      caption_anim: clip.caption_anim || 'pop',
      bgm: clip.bgm || '',
    });
    setDirty(false);
    setShowLiveOverlay(false);
    setErr('');
  }, [clip]);

  if (!clip || !form) return null;

  const patch = (delta, triggerPreview = false) => {
    setForm((f) => ({ ...f, ...delta }));
    setDirty(true);
    if (triggerPreview) setShowLiveOverlay(true);
    setErr('');
  };

  const estDuration = Math.max(
    4,
    Math.round((Number(clip.length || 30) - form.trim_start_delta + form.trim_end_delta) * 10) / 10
  );

  const palette = resolvePalette(form.caption_style, form);
  const hasCustomColors = Boolean(form.primary_color || form.active_color || form.hot_color);

  const handleFontPick = async (file) => {
    if (!file) return;
    setUploadingFont(true);
    try {
      const added = await onUploadFont(file);
      if (added?.name) patch({ font: added.name }, true);
    } catch (e) {
      setErr(e.message || 'Could not upload font file.');
    } finally {
      setUploadingFont(false);
    }
  };

  const handleApply = async () => {
    setSaving(true);
    setErr('');
    const effectiveLayout =
      form.layout === 'split' && form.cam_pos && form.cam_pos !== 'auto'
        ? `split-${form.cam_pos}`
        : form.layout;
    try {
      await onSave({
        job_id: jobId,
        file: clip.file,
        story_text: form.story_text,
        story_pos: form.story_pos,
        with_subs: form.with_subs,
        caption_style: form.caption_style,
        font: form.font,
        layout: effectiveLayout,
        primary_color: form.primary_color,
        active_color: form.active_color,
        hot_color: form.hot_color,
        caption_y: form.caption_y,
        caption_caps: form.caption_caps,
        trim_start_delta: form.trim_start_delta,
        trim_end_delta: form.trim_end_delta,
        hook: form.hook,
        font_size: form.font_size,
        caption_anim: form.caption_anim,
        bgm: form.bgm,
      });
      setDirty(false);
      setShowLiveOverlay(false);
    } catch (e) {
      setErr(e.message || 'Could not update clip.');
    } finally {
      setSaving(false);
    }
  };

  const videoSrc = apiUrl(`/files/${jobId}/${clip.file}${cacheBuster ? `?v=${cacheBuster}` : ''}`);
  const thumbSrc = clip.thumb
    ? apiUrl(`/files/${jobId}/${clip.thumb}${cacheBuster ? `?v=${cacheBuster}` : ''}`)
    : undefined;

  // Live preview positioning calculation matching FFmpeg 1080x1920 layout
  const capBottomPct = Math.min(52, Math.max(12, ((form.caption_y || 480) / 1920) * 100));
  const scaledFontPx = Math.max(14, Math.min(28, Math.round(((form.font_size || 84) / 1080) * 310)));
  const getStoryTopPct = () => {
    if (form.story_pos === 'top') return '13%';
    if (form.story_pos === 'upper') return '27%';
    if (form.story_pos === 'middle') return '50%';
    if (form.story_pos === 'lower') return '63%';
    if (form.layout === 'split') return '36%';
    if (form.layout === 'podcast') return '50%';
    return '28%';
  };

  return (
    <div className="wrap">
      {/* Editor Header */}
      <div className="section-bar" style={{ paddingTop: 22 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
          <button type="button" className="btn-secondary" onClick={onBack}>
            <ArrowLeft size={14.5} />
            <span>Back to Moments</span>
          </button>
          <div style={{ minWidth: 0 }}>
            <h1
              className="section-title"
              style={{
                fontSize: 20,
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
              }}
            >
              {cleanClipTitle(clip)}
            </h1>
            <p className="section-sub" style={{ fontSize: 12.5 }}>
              {clip.source_end_time
                ? `${clip.source_time} – ${clip.source_end_time}`
                : clip.source_time}{' '}
              &middot; {clip.length}s
            </p>
          </div>
        </div>

        <a
          href={apiUrl(`/files/${jobId}/${clip.file}?dl=1`)}
          download
          className="btn-primary"
          style={{ padding: '9px 16px', fontSize: 13.5 }}
        >
          <Download size={14.5} />
          <span>Download MP4</span>
        </a>
      </div>

      {/* 2-Column Clean Editor */}
      <div className="editor-layout">
        {/* Left: Large 9:16 Vertical Video Preview + Instant Live Text Overlay */}
        <div className="editor-stage-card">
          <div className="vertical-player">
            <video
              key={`${clip.file}-${cacheBuster || 0}`}
              src={videoSrc}
              poster={thumbSrc}
              controls
              playsInline
            />

            {/* Live Instant Text Preview Overlay while customizing */}
            {showLiveOverlay && (
              <div className="live-overlay-layer">
                <span className="live-overlay-badge">LIVE TEXT PREVIEW</span>

                {form.story_text?.trim() && (
                  <div
                    style={{
                      position: 'absolute',
                      top: getStoryTopPct(),
                      transform: 'translateY(-50%)',
                      left: '6%',
                      right: '6%',
                      textAlign: 'center',
                      fontFamily: `"${form.font}", var(--font-display)`,
                      fontSize: 16,
                      fontWeight: 800,
                      color: '#ffffff',
                      textShadow:
                        '0 2px 6px #000, -1.5px -1.5px 0 #000, 1.5px -1.5px 0 #000, -1.5px 1.5px 0 #000, 1.5px 1.5px 0 #000',
                      lineHeight: 1.2,
                    }}
                  >
                    {form.story_text.trim()}
                  </div>
                )}

                {form.with_subs && (
                  <div
                    style={{
                      position: 'absolute',
                      bottom: `${capBottomPct}%`,
                      left: '6%',
                      right: '6%',
                      textAlign: 'center',
                    }}
                  >
                    <span
                      style={{
                        display: 'inline-block',
                        padding: palette.boxed ? '4px 10px' : 0,
                        borderRadius: palette.boxed ? 7 : 0,
                        background: palette.boxed ? 'rgba(14,14,18,0.84)' : 'transparent',
                        fontFamily: `"${form.font}", var(--font-display)`,
                        fontSize: scaledFontPx,
                        fontWeight: 800,
                        lineHeight: 1.1,
                        color: palette.primary,
                        textShadow: palette.boxed
                          ? 'none'
                          : '0 2px 6px #000, -1.5px -1.5px 0 #000, 1.5px -1.5px 0 #000, -1.5px 1.5px 0 #000, 1.5px 1.5px 0 #000',
                      }}
                    >
                      {form.caption_caps ? 'NO ' : 'No '}
                      <span style={{ color: palette.active }}>
                        {form.caption_caps ? 'WAY ' : 'way '}
                      </span>
                      <span style={{ color: palette.hot }}>
                        {form.caption_caps ? 'BRO!' : 'bro!'}
                      </span>
                    </span>
                  </div>
                )}
              </div>
            )}
          </div>

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              fontSize: 12.5,
              color: 'var(--ink-3)',
            }}
          >
            <button
              type="button"
              className="btn-ghost"
              style={{
                padding: '4px 8px',
                fontSize: 12,
                color: showLiveOverlay ? 'var(--accent)' : 'var(--ink-2)',
              }}
              onClick={() => setShowLiveOverlay((v) => !v)}
            >
              <Eye size={13} />
              <span>{showLiveOverlay ? 'Hide text preview' : 'Preview text live'}</span>
            </button>

            <span style={{ color: dirty ? 'var(--accent)' : 'var(--good)', fontWeight: 500 }}>
              {saving
                ? 'Rendering clip...'
                : dirty
                ? 'Unsaved edits'
                : 'Up to date'}
            </span>
          </div>
        </div>

        {/* Right: Focused Editing Controls */}
        <div className="editor-panel">
          {/* 1. Video Format & Framing */}
          <div>
            <div className="field-label">Video format &amp; framing (9:16)</div>
            <div className="choice-grid-5">
              {FRAMING_OPTIONS.map((opt) => {
                const active = form.layout === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    className={`choice-card ${active ? 'active' : ''}`}
                    onClick={() => patch({ layout: opt.id })}
                  >
                    <div style={{ fontSize: 12.5, fontWeight: 600 }}>{opt.name}</div>
                    <div style={{ fontSize: 11, color: 'var(--ink-3)', marginTop: 2 }}>
                      {opt.desc}
                    </div>
                  </button>
                );
              })}
            </div>

            {form.layout === 'split' && (
              <div style={{ marginTop: 10 }}>
                <label className="field-label" htmlFor="ed-cam-pos">
                  Facecam position
                </label>
                <select
                  id="ed-cam-pos"
                  name="camPos"
                  className="select"
                  value={form.cam_pos}
                  onChange={(e) => patch({ cam_pos: e.target.value })}
                >
                  {CAM_POSITIONS.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {/* 2. On-Screen Headline & Placement */}
          <div className="editor-headline-row">
            <div>
              <label className="field-label" htmlFor="ed-headline">
                On-screen headline
              </label>
              <input
                id="ed-headline"
                name="headline"
                className="input"
                maxLength={90}
                value={form.story_text}
                onChange={(e) => patch({ story_text: e.target.value }, true)}
                placeholder="Type custom title shown on video"
              />
            </div>

            <div>
              <div className="field-label">Headline placement</div>
              <div className="seg-mini">
                {HEADLINE_POSITIONS.map((pos) => (
                  <button
                    key={pos.id}
                    type="button"
                    className={form.story_pos === pos.id ? 'active' : ''}
                    onClick={() => patch({ story_pos: pos.id }, true)}
                  >
                    {pos.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* 3. Subtitles & Case Toggles */}
          <div className="editor-toggle-row">
            <div
              role="switch"
              aria-checked={form.with_subs}
              tabIndex={0}
              className="toggle-row"
              style={{
                padding: '11px 13px',
                borderRadius: 11,
                background: 'var(--surface-2)',
                border: '1px solid var(--border)',
              }}
              onClick={() => patch({ with_subs: !form.with_subs }, true)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  patch({ with_subs: !form.with_subs }, true);
                }
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: 13 }}>Automatic subtitles</div>
                <div style={{ fontSize: 11.5, color: 'var(--ink-3)' }}>Word-synced captions</div>
              </div>
              <div className={`toggle-track ${form.with_subs ? 'on' : ''}`}>
                <motion.div
                  className="toggle-knob"
                  layout
                  transition={{ type: 'spring', stiffness: 560, damping: 34 }}
                />
              </div>
            </div>

            <div
              role="switch"
              aria-checked={form.caption_caps}
              tabIndex={0}
              className="toggle-row"
              style={{
                padding: '11px 13px',
                borderRadius: 11,
                background: 'var(--surface-2)',
                border: '1px solid var(--border)',
                opacity: form.with_subs ? 1 : 0.45,
              }}
              onClick={() => form.with_subs && patch({ caption_caps: !form.caption_caps }, true)}
              onKeyDown={(e) => {
                if ((e.key === 'Enter' || e.key === ' ') && form.with_subs) {
                  e.preventDefault();
                  patch({ caption_caps: !form.caption_caps }, true);
                }
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: 13 }}>ALL CAPS text</div>
                <div style={{ fontSize: 11.5, color: 'var(--ink-3)' }}>Off keeps natural case</div>
              </div>
              <div className={`toggle-track ${form.caption_caps ? 'on' : ''}`}>
                <motion.div
                  className="toggle-knob"
                  layout
                  transition={{ type: 'spring', stiffness: 560, damping: 34 }}
                />
              </div>
            </div>
          </div>

          {/* 4. Caption Style, Font & Custom Colors */}
          <div style={{ opacity: form.with_subs ? 1 : 0.45, transition: 'opacity 0.2s', display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div>
              <div className="field-label">Caption style</div>
              <div className="choice-grid-4">
                {CAPTION_STYLES.map((style) => {
                  const active = form.caption_style === style.id;
                  return (
                    <button
                      key={style.id}
                      type="button"
                      disabled={!form.with_subs}
                      className={`choice-card ${active ? 'active' : ''}`}
                      onClick={() =>
                        patch(
                          {
                            caption_style: style.id,
                            primary_color: '',
                            active_color: '',
                            hot_color: '',
                          },
                          true
                        )
                      }
                    >
                      <div
                        style={{
                          display: 'inline-block',
                          fontFamily: `"${form.font}", var(--font-display)`,
                          fontWeight: 800,
                          fontSize: 13,
                          padding: style.boxed ? '2px 7px' : 0,
                          borderRadius: 5,
                          background: style.boxed ? '#141418' : 'transparent',
                          color: style.active,
                          marginBottom: 5,
                        }}
                      >
                        Aa
                      </div>
                      <div style={{ fontSize: 12.5, fontWeight: 600 }}>{style.name}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Font + Custom Upload */}
            <div>
              <label className="field-label" htmlFor="ed-font">
                Caption font
              </label>
              <div style={{ display: 'flex', gap: 8 }}>
                <select
                  id="ed-font"
                  name="captionFont"
                  className="select"
                  value={form.font}
                  style={{ fontFamily: `"${form.font}", var(--font-sans)` }}
                  onChange={(e) => patch({ font: e.target.value }, true)}
                >
                  {fonts.map((f) => (
                    <option key={`${f.name}-${f.file}`} value={f.name}>
                      {f.name}
                    </option>
                  ))}
                </select>

                <input
                  ref={fontInputRef}
                  id="font-upload-input"
                  name="customFont"
                  type="file"
                  aria-label="Upload custom font file"
                  accept=".ttf,.otf"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    handleFontPick(e.target.files?.[0]);
                    e.target.value = '';
                  }}
                />
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={uploadingFont}
                  onClick={() => fontInputRef.current?.click()}
                  title="Upload custom .ttf or .otf font"
                >
                  {uploadingFont ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                  <span>Upload Font</span>
                </button>
              </div>
            </div>

            {/* Custom Text Colors & Caption Vertical Position */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
              <div>
                <div className="field-label">
                  <span>Custom text colors</span>
                  {hasCustomColors && (
                    <button
                      type="button"
                      className="btn-ghost"
                      style={{ padding: '1px 5px', fontSize: 11.5, color: 'var(--accent)' }}
                      onClick={() =>
                        patch({ primary_color: '', active_color: '', hot_color: '' }, true)
                      }
                    >
                      <RotateCcw size={11} /> Reset
                    </button>
                  )}
                </div>
                <div className="color-swatch-bar">
                  <label className="color-chip-label" htmlFor="ed-col-base">
                    <input
                      id="ed-col-base"
                      name="baseColor"
                      type="color"
                      disabled={!form.with_subs}
                      value={palette.primary}
                      onChange={(e) => patch({ primary_color: e.target.value }, true)}
                    />
                    <span>Text</span>
                  </label>
                  <label className="color-chip-label" htmlFor="ed-col-act">
                    <input
                      id="ed-col-act"
                      name="activeColor"
                      type="color"
                      disabled={!form.with_subs}
                      value={palette.active}
                      onChange={(e) => patch({ active_color: e.target.value }, true)}
                    />
                    <span>Highlight</span>
                  </label>
                  <label className="color-chip-label" htmlFor="ed-col-hot">
                    <input
                      id="ed-col-hot"
                      name="hotColor"
                      type="color"
                      disabled={!form.with_subs}
                      value={palette.hot}
                      onChange={(e) => patch({ hot_color: e.target.value }, true)}
                    />
                    <span>Hype</span>
                  </label>
                </div>
              </div>

              <div>
                <div className="field-label">
                  <span>Caption position</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5 }}>{form.caption_y}px</span>
                </div>
                <div className="seg-mini">
                  {CAPTION_POSITIONS.map((cp) => {
                    const isNear = Math.abs((form.caption_y || 480) - cp.y) < 90;
                    return (
                      <button
                        key={cp.id}
                        type="button"
                        disabled={!form.with_subs}
                        className={isNear ? 'active' : ''}
                        onClick={() => patch({ caption_y: cp.y }, true)}
                      >
                        {cp.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>

          {/* 5. Basic Video Trimming */}
          <div
            style={{
              padding: 15,
              borderRadius: 13,
              background: 'var(--surface-2)',
              border: '1px solid var(--border)',
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                marginBottom: 11,
              }}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, fontWeight: 600 }}>
                <Scissors size={14} color="var(--accent)" />
                Trim clip
              </span>
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--ink-2)' }}>
                New length: {estDuration}s
              </span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
              <div>
                <label className="field-label" htmlFor="trim-start">
                  <span>Start offset</span>
                  <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent)' }}>
                    {form.trim_start_delta > 0 ? `+${form.trim_start_delta}s` : `${form.trim_start_delta}s`}
                  </span>
                </label>
                <input
                  id="trim-start"
                  name="trimStart"
                  type="range"
                  min={-6}
                  max={6}
                  step={0.5}
                  className="range"
                  value={form.trim_start_delta}
                  onChange={(e) => patch({ trim_start_delta: Number(e.target.value) })}
                />
              </div>

              <div>
                <label className="field-label" htmlFor="trim-end">
                  <span>End offset</span>
                  <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent)' }}>
                    {form.trim_end_delta > 0 ? `+${form.trim_end_delta}s` : `${form.trim_end_delta}s`}
                  </span>
                </label>
                <input
                  id="trim-end"
                  name="trimEnd"
                  type="range"
                  min={-6}
                  max={6}
                  step={0.5}
                  className="range"
                  value={form.trim_end_delta}
                  onChange={(e) => patch({ trim_end_delta: Number(e.target.value) })}
                />
              </div>
            </div>
          </div>

          {/* 6. Secondary / Advanced Options (Collapsed by default) */}
          <div>
            <button
              type="button"
              aria-expanded={showMore}
              className="btn-ghost"
              style={{ padding: '6px 2px', fontSize: 13 }}
              onClick={() => setShowMore((v) => !v)}
            >
              <span>More options</span>
              <motion.span animate={{ rotate: showMore ? 180 : 0 }} transition={{ duration: 0.18 }}>
                <ChevronDown size={15} />
              </motion.span>
            </button>

            <AnimatePresence>
              {showMore && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                  style={{ overflow: 'hidden' }}
                >
                  <div
                    style={{
                      marginTop: 10,
                      padding: 16,
                      borderRadius: 12,
                      background: 'var(--surface-2)',
                      border: '1px solid var(--border)',
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                      gap: 14,
                    }}
                  >
                    <div>
                      <label className="field-label" htmlFor="ed-hook">
                        Intro hook (first 3s)
                      </label>
                      <input
                        id="ed-hook"
                        name="introHook"
                        className="input"
                        maxLength={60}
                        value={form.hook}
                        onChange={(e) => patch({ hook: e.target.value })}
                        placeholder="Optional opener banner"
                      />
                    </div>

                    <div>
                      <label className="field-label" htmlFor="ed-anim">
                        Caption motion
                      </label>
                      <select
                        id="ed-anim"
                        name="captionMotion"
                        className="select"
                        value={form.caption_anim}
                        onChange={(e) => patch({ caption_anim: e.target.value })}
                      >
                        {CAPTION_ANIMS.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="field-label" htmlFor="ed-size">
                        <span>Caption size</span>
                        <span style={{ fontFamily: 'var(--font-mono)' }}>{form.font_size}px</span>
                      </label>
                      <input
                        id="ed-size"
                        name="captionSize"
                        type="range"
                        min={60}
                        max={110}
                        step={2}
                        className="range"
                        style={{ marginTop: 10 }}
                        value={form.font_size}
                        onChange={(e) => patch({ font_size: Number(e.target.value) }, true)}
                      />
                    </div>

                    <div>
                      <label className="field-label" htmlFor="ed-bgm">
                        Background music
                      </label>
                      <select
                        id="ed-bgm"
                        name="bgmTrack"
                        className="select"
                        value={form.bgm}
                        onChange={(e) => patch({ bgm: e.target.value })}
                      >
                        <option value="">None</option>
                        <option value="auto">Subtle studio beat</option>
                        {bgmTracks.map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {err && (
            <div className="inline-error" role="alert">
              <AlertCircle size={15} />
              <span>{err}</span>
            </div>
          )}

          {/* Save & Download Action Row */}
          <div className="editor-footer-actions">
            <button
              type="button"
              className="btn-primary"
              disabled={saving || !dirty}
              onClick={handleApply}
              style={{ minWidth: 168 }}
            >
              {saving ? (
                <>
                  <Loader2 size={15} className="spin" />
                  <span>Updating clip...</span>
                </>
              ) : (
                <>
                  <Check size={15} />
                  <span>Apply Changes</span>
                </>
              )}
            </button>

            <a
              href={apiUrl(`/files/${jobId}/${clip.file}?dl=1`)}
              download
              className="btn-secondary"
            >
              <Download size={14.5} />
              <span>Download MP4</span>
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
