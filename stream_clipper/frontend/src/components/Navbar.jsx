import React, { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { SlidersHorizontal, Sun, Moon, FolderOpen, Film, Sparkles } from 'lucide-react';

export function Navbar({
  view,
  onNavigate,
  vaultCount,
  theme,
  onToggleTheme,
  prefs,
  onPrefsChange,
  onOpenFolder,
  isCloud = false,
  engineConnected = true,
  engineUrl = '',
  onSaveEngineUrl,
  isRunning,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [urlDraft, setUrlDraft] = useState(engineUrl);
  const popRef = useRef(null);

  useEffect(() => {
    setUrlDraft(engineUrl);
  }, [engineUrl]);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onDocClick = (e) => {
      if (popRef.current && !popRef.current.contains(e.target)) setMenuOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const navItems = [
    { id: 'studio', label: 'Studio', icon: Sparkles },
    { id: 'vault', label: 'My Clips', icon: Film, count: vaultCount || 0 },
  ];

  return (
    <header className="topbar">
      <div className="wrap topbar-inner">
        <button
          type="button"
          className="brand-btn"
          onClick={() => onNavigate('studio')}
          aria-label="Tex Clip Home"
        >
          <span className="brand-mark">
            <img
              src="/branding/texclip_badge.png"
              alt=""
              onError={(e) => {
                e.currentTarget.style.display = 'none';
              }}
            />
          </span>
          <span className="brand-wordmark">Tex Clip</span>
        </button>

        <nav className="nav-center" aria-label="Main Navigation">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active =
              item.id === 'studio' ? view !== 'vault' : view === 'vault';
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-link ${active ? 'active' : ''}`}
                onClick={() => onNavigate(item.id)}
              >
                {active && (
                  <motion.span
                    layoutId="texclip-nav-pill"
                    className="nav-pill"
                    transition={{ type: 'spring', stiffness: 500, damping: 36 }}
                  />
                )}
                <Icon size={14} strokeWidth={2} />
                <span>{item.label}</span>
                {item.count > 0 && <span className="nav-count">{item.count}</span>}
              </button>
            );
          })}
        </nav>

        <div className="nav-right" ref={popRef}>
          {isRunning && (
            <span
              style={{
                fontSize: 12,
                fontWeight: 500,
                color: 'var(--accent)',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                marginRight: 4,
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: '50%',
                  background: 'var(--accent)',
                }}
              />
              Analyzing
            </span>
          )}

          <button
            type="button"
            className="icon-btn"
            aria-label="Clip Preferences"
            aria-expanded={menuOpen}
            title="Clip Preferences"
            onClick={() => setMenuOpen((v) => !v)}
          >
            <SlidersHorizontal size={15.5} />
          </button>

          <button
            type="button"
            className="icon-btn"
            aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            title={theme === 'dark' ? 'Light theme' : 'Dark theme'}
            onClick={(e) => onToggleTheme(e)}
          >
            {theme === 'dark' ? <Sun size={15.5} /> : <Moon size={15.5} />}
          </button>

          <AnimatePresence>
            {menuOpen && (
              <motion.div
                className="popover-menu"
                initial={{ opacity: 0, y: 6, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 4, scale: 0.98 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
              >
                <div style={{ fontWeight: 600, fontSize: 13.5 }}>Default Clip Preferences</div>

                <div>
                  <label className="field-label" htmlFor="pref-count">
                    Clips to generate
                  </label>
                  <select
                    id="pref-count"
                    className="select"
                    value={prefs.count}
                    onChange={(e) => onPrefsChange({ count: Number(e.target.value) })}
                  >
                    <option value={3}>3 clips (Fastest)</option>
                    <option value={5}>5 clips (Recommended)</option>
                    <option value={8}>8 clips</option>
                  </select>
                </div>

                <div>
                  <label className="field-label" htmlFor="pref-length">
                    Target clip length
                  </label>
                  <select
                    id="pref-length"
                    className="select"
                    value={prefs.length}
                    onChange={(e) => onPrefsChange({ length: Number(e.target.value) })}
                  >
                    <option value={30}>30 seconds</option>
                    <option value={35}>35 seconds (Recommended)</option>
                    <option value={45}>45 seconds</option>
                    <option value={60}>60 seconds</option>
                  </select>
                </div>

                <div>
                  <label className="field-label" htmlFor="pref-lang">
                    Spoken language
                  </label>
                  <select
                    id="pref-lang"
                    className="select"
                    value={prefs.language}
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

                <div
                  role="switch"
                  aria-checked={prefs.subtitles}
                  tabIndex={0}
                  className="toggle-row"
                  onClick={() => onPrefsChange({ subtitles: !prefs.subtitles })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onPrefsChange({ subtitles: !prefs.subtitles });
                    }
                  }}
                >
                  <span style={{ fontSize: 13, fontWeight: 500 }}>Automatic subtitles</span>
                  <div className={`toggle-track ${prefs.subtitles ? 'on' : ''}`}>
                    <motion.div
                      className="toggle-knob"
                      layout
                      transition={{ type: 'spring', stiffness: 560, damping: 34 }}
                    />
                  </div>
                </div>

                {!isCloud && engineConnected && (
                  <div style={{ paddingTop: 10, borderTop: '1px solid var(--border)' }}>
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ width: '100%' }}
                      onClick={() => {
                        setMenuOpen(false);
                        onOpenFolder();
                      }}
                    >
                      <FolderOpen size={14} />
                      <span>Open Downloads Folder</span>
                    </button>
                  </div>
                )}

                {(!engineConnected || engineUrl) && (
                  <div style={{ paddingTop: 10, borderTop: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 7 }}>
                    <label className="field-label" htmlFor="pref-engine-url" style={{ marginBottom: 0 }}>
                      <span>Processing engine URL</span>
                      <span style={{ color: engineConnected ? 'var(--good)' : 'var(--accent)', fontSize: 11 }}>
                        {engineConnected ? 'Connected' : 'Not connected'}
                      </span>
                    </label>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <input
                        id="pref-engine-url"
                        name="engineUrl"
                        className="input"
                        style={{ padding: '7px 9px', fontSize: 12 }}
                        placeholder="http://127.0.0.1:8765"
                        value={urlDraft}
                        onChange={(e) => setUrlDraft(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: '6px 10px', fontSize: 12 }}
                        onClick={() => onSaveEngineUrl && onSaveEngineUrl(urlDraft)}
                      >
                        Connect
                      </button>
                    </div>
                  </div>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </header>
  );
}
