import React, { useCallback, useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { CheckCircle2, AlertCircle, Sparkles } from 'lucide-react';
import { DEFAULT_PREFS, PREFS_KEY, isValidUrlOrVideo } from './constants';
import {
  BUNDLED_STATIC_FONTS,
  fetchSystem,
  getApiBase,
  setApiBase,
  registerFontFaces,
  probeSource,
  uploadVideoFile,
  uploadCustomFont,
  startClipJob,
  fetchJobStatus,
  reeditClipApi,
  fetchHistory,
  fetchSessionJob,
  deleteSessionJob,
  openOutputFolder,
} from './utils/api';
import { Navbar } from './components/Navbar';
import { HomeHero } from './components/HomeHero';
import { AnalysisProgress } from './components/AnalysisProgress';
import { MomentsResults } from './components/MomentsResults';
import { PreviewModal } from './components/PreviewModal';
import { ClipEditor } from './components/ClipEditor';
import { MyClips } from './components/MyClips';

export default function App() {
  // Views: 'home' | 'analyzing' | 'results' | 'editor' | 'vault'
  const [view, setView] = useState('home');
  const [theme, setTheme] = useState(() => localStorage.getItem('texclip_theme') || 'dark');
  const [prefs, setPrefs] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(PREFS_KEY) || 'null');
      return saved ? { ...DEFAULT_PREFS, ...saved } : DEFAULT_PREFS;
    } catch {
      return DEFAULT_PREFS;
    }
  });

  const [fonts, setFonts] = useState(BUNDLED_STATIC_FONTS);
  const [bgmTracks, setBgmTracks] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [isCloud, setIsCloud] = useState(false);
  const [engineConnected, setEngineConnected] = useState(true);
  const [engineUrl, setEngineUrl] = useState(() => getApiBase());

  // Single clean video source state
  const [urlInput, setUrlInput] = useState('');
  const [probed, setProbed] = useState(null);
  const [probing, setProbing] = useState(false);
  const [inputError, setInputError] = useState('');
  const [uploadProgress, setUploadProgress] = useState(null);

  // Active analysis / results / editor state
  const [activeJobId, setActiveJobId] = useState('');
  const [sessionTitle, setSessionTitle] = useState('');
  const [clips, setClips] = useState([]);
  const [canReedit, setCanReedit] = useState(true);
  const [jobState, setJobState] = useState(null);
  const [isRunning, setIsRunning] = useState(false);

  const [previewState, setPreviewState] = useState(null); // { clip, index }
  const [editingClip, setEditingClip] = useState(null);
  const [cacheBusters, setCacheBusters] = useState({});
  const [toasts, setToasts] = useState([]);

  const pollRef = useRef(null);

  const pushToast = useCallback((message, tone = 'info') => {
    const id = `${Date.now()}_${Math.random()}`;
    setToasts((prev) => [...prev.slice(-2), { id, message, tone }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((x) => x.id !== id));
    }, 3000);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      localStorage.setItem('texclip_theme', theme);
    } catch {
      // ignore
    }
  }, [theme]);

  const hydrateBackend = useCallback(async (silent = true) => {
    try {
      const sys = await fetchSystem();
      const flist = sys.fonts?.length ? sys.fonts : BUNDLED_STATIC_FONTS;
      setFonts(flist);
      setBgmTracks(sys.bgm || []);
      setSessions(sys.sessions || []);
      setIsCloud(Boolean(sys.is_cloud));
      setEngineConnected(true);
      await registerFontFaces(flist);
      return true;
    } catch {
      setEngineConnected(false);
      setFonts(BUNDLED_STATIC_FONTS);
      await registerFontFaces(BUNDLED_STATIC_FONTS);
      if (!silent) {
        pushToast('Could not connect to processing engine at that URL.', 'error');
      }
      return false;
    }
  }, [pushToast]);

  useEffect(() => {
    hydrateBackend(true);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [hydrateBackend]);

  const handleSaveEngineUrl = async (nextUrl) => {
    const clean = setApiBase(nextUrl);
    setEngineUrl(clean);
    const ok = await hydrateBackend(false);
    if (ok) pushToast('Connected to Tex Clip engine!', 'success');
    return ok;
  };

  const updatePrefs = (delta) => {
    setPrefs((prev) => {
      const next = { ...prev, ...delta };
      try {
        localStorage.setItem(PREFS_KEY, JSON.stringify(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const toggleTheme = () => {
    setTheme((t) => (t === 'dark' ? 'light' : 'dark'));
  };

  const navigateTo = (target) => {
    window.scrollTo({ top: 0, behavior: 'instant' });
    if (target === 'vault') {
      setView('vault');
      fetchHistory().then(setSessions).catch(() => {});
      return;
    }
    if (isRunning) {
      setView('analyzing');
    } else if (clips.length > 0 && view === 'vault') {
      setView('results');
    } else {
      setView('home');
    }
  };

  const startNewVideo = () => {
    window.scrollTo({ top: 0, behavior: 'instant' });
    setEditingClip(null);
    setPreviewState(null);
    setInputError('');
    setView('home');
  };

  // URL Inspect (silent preview strip under URL bar)
  const handleInspectUrl = async (raw) => {
    const val = (raw || '').trim();
    const check = isValidUrlOrVideo(val);
    if (!check.ok) return;
    setProbing(true);
    setInputError('');
    try {
      const info = await probeSource(val);
      setProbed(info);
    } catch (e) {
      setProbed(null);
      setInputError(e.message || 'Could not read that video link.');
    } finally {
      setProbing(false);
    }
  };

  const handlePasteClick = async () => {
    try {
      const clipText = (await navigator.clipboard.readText()).trim();
      if (!clipText) {
        pushToast('Clipboard is empty', 'error');
        return;
      }
      setUrlInput(clipText);
      setInputError('');
      handleInspectUrl(clipText);
    } catch {
      pushToast('Use Ctrl+V inside the link box to paste', 'info');
    }
  };

  const handleUploadFile = async (file) => {
    setInputError('');
    setUploadProgress({ name: file.name, pct: 3 });
    try {
      const res = await uploadVideoFile(file, (pct) => {
        setUploadProgress({ name: file.name, pct });
      });
      setUrlInput(res.path);
      setProbed(res);
      setUploadProgress(null);
      pushToast(`Ready to analyze "${file.name}"`, 'success');
    } catch (e) {
      setUploadProgress(null);
      setInputError(e.message || 'Could not upload video file.');
    }
  };

  const handleClearSource = () => {
    setUrlInput('');
    setProbed(null);
    setInputError('');
  };

  // Start real backend video analysis & clipping
  const handleAnalyze = async () => {
    const check = isValidUrlOrVideo(urlInput);
    if (!check.ok) {
      setInputError(check.reason);
      return;
    }
    if (!engineConnected) {
      setInputError(
        'Connect your Tex Clip processing engine first: open Preferences (top-right) and enter your server URL (or run python app.py locally on http://127.0.0.1:8765).'
      );
      return;
    }
    setInputError('');
    if (pollRef.current) clearInterval(pollRef.current);

    setIsRunning(true);
    setClips([]);
    setCanReedit(true);
    setEditingClip(null);
    setSessionTitle(probed?.title || 'Your Video');
    setJobState({
      state: 'running',
      stage: 'reading',
      stage_detail: 'Reading video...',
      progress: 3,
      error: '',
    });
    setView('analyzing');
    window.scrollTo({ top: 0, behavior: 'instant' });

    const payload = {
      sources: [check.normalized || urlInput.trim()],
      labels: [probed?.channel || probed?.title || ''],
      count: Number(prefs.count || 5),
      length: Number(prefs.length || 35),
      language: prefs.language || '',
      subtitles: Boolean(prefs.subtitles),
      layout: prefs.layout || 'auto',
      cam_pos: prefs.cam_pos || 'auto',
      font: prefs.font || 'Montserrat',
      caption_style: prefs.caption_style || 'editorial',
      caption_caps: prefs.caption_caps !== false,
      caption_y: Number(prefs.caption_y || 480),
      primary_color: prefs.primary_color || '',
      active_color: prefs.active_color || '',
      hot_color: prefs.hot_color || '',
      story_text: prefs.story_text || '',
      model: 'base',
      max_height: 1080,
      effects: true,
      auto_story: true,
      emoji_pop: false,
      sfx: false,
      hook: '',
      watermark: '@TexClip',
      logo_corner: 'none',
    };

    try {
      const { id } = await startClipJob(payload);
      setActiveJobId(id);

      pollRef.current = setInterval(async () => {
        try {
          const st = await fetchJobStatus(id);
          setJobState(st);
          const readyClips =
            st.state === 'done' && st.result?.clips
              ? st.result.clips
              : st.partial_clips || [];
          if (readyClips.length) setClips(readyClips);
          if (st.result?.title) setSessionTitle(st.result.title);

          if (st.state === 'error') {
            clearInterval(pollRef.current);
            setIsRunning(false);
          } else if (st.state === 'done') {
            clearInterval(pollRef.current);
            setIsRunning(false);
            setView('results');
            window.scrollTo({ top: 0, behavior: 'smooth' });
            pushToast(`Created ${readyClips.length} clips`, 'success');
            fetchHistory().then(setSessions).catch(() => {});
          }
        } catch {
          // retry next tick
        }
      }, 1100);
    } catch (e) {
      setIsRunning(false);
      setJobState({
        state: 'error',
        stage: 'reading',
        progress: 0,
        error: e.message || 'Could not start video analysis.',
      });
    }
  };

  // Clip Editor apply & custom font upload
  const handleSaveClipEdit = async (payload) => {
    const res = await reeditClipApi(payload);
    const updated = res.clip;
    setClips((prev) => prev.map((c) => (c.file === updated.file ? updated : c)));
    setEditingClip(updated);
    setCacheBusters((prev) => ({ ...prev, [updated.file]: Date.now() }));
    pushToast('Clip updated', 'success');
  };

  const handleUploadCustomFont = async (file) => {
    const res = await uploadCustomFont(file);
    const nextFonts = res.fonts || [];
    setFonts(nextFonts);
    await registerFontFaces(nextFonts);
    if (res.font?.name) {
      pushToast(`Added font "${res.font.name}"`, 'success');
    }
    return res.font;
  };

  // Open / Delete saved session from My Clips
  const handleOpenSession = async (jid) => {
    try {
      const data = await fetchSessionJob(jid);
      setActiveJobId(jid);
      setSessionTitle(data.title || 'Saved Project');
      setClips(data.clips || []);
      setCanReedit(Boolean(data.can_reedit));
      setEditingClip(null);
      setPreviewState(null);
      setView('results');
      window.scrollTo({ top: 0, behavior: 'instant' });
    } catch (e) {
      pushToast(e.message || 'Could not open project', 'error');
    }
  };

  const handleDeleteSession = async (jid) => {
    try {
      await deleteSessionJob(jid);
      setSessions((prev) => prev.filter((s) => s.id !== jid));
      if (activeJobId === jid) {
        setActiveJobId('');
        setClips([]);
      }
      pushToast('Project deleted');
    } catch (e) {
      pushToast(e.message || 'Could not delete project', 'error');
    }
  };

  return (
    <>
      <div className="page-ambient" />
      <div className="app-root">
        <Navbar
          view={view}
          onNavigate={navigateTo}
          vaultCount={sessions.length}
          theme={theme}
          onToggleTheme={toggleTheme}
          prefs={prefs}
          onPrefsChange={updatePrefs}
          onOpenFolder={() => openOutputFolder(activeJobId)}
          isCloud={isCloud}
          engineConnected={engineConnected}
          engineUrl={engineUrl}
          onSaveEngineUrl={handleSaveEngineUrl}
          isRunning={isRunning}
        />

        <main style={{ flex: 1 }}>
          <AnimatePresence mode="wait">
            {view === 'home' && (
              <motion.div
                key="v-home"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.18 }}
              >
                <HomeHero
                  url={urlInput}
                  onUrlChange={(val) => {
                    setUrlInput(val);
                    setInputError('');
                    if (!val.trim()) setProbed(null);
                  }}
                  probed={probed}
                  probing={probing}
                  error={inputError}
                  uploadProgress={uploadProgress}
                  onPasteClick={handlePasteClick}
                  onInspectUrl={handleInspectUrl}
                  onUploadFile={handleUploadFile}
                  onAnalyze={handleAnalyze}
                  onClearSource={handleClearSource}
                  prefs={prefs}
                  onPrefsChange={updatePrefs}
                  fonts={fonts}
                  onUploadFont={handleUploadCustomFont}
                  recentSessions={sessions}
                  onOpenSession={handleOpenSession}
                  onViewAllClips={() => navigateTo('vault')}
                />
              </motion.div>
            )}

            {view === 'analyzing' && (
              <motion.div
                key="v-analyzing"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              >
                <AnalysisProgress
                  jobState={jobState}
                  sourcePreview={probed}
                  onBackToHome={startNewVideo}
                />
                {clips.length > 0 && (
                  <MomentsResults
                    jobId={activeJobId}
                    sessionTitle={sessionTitle}
                    clips={clips}
                    canReedit={false}
                    isDone={false}
                    cacheBusters={cacheBusters}
                    onPreview={(clip, index) => setPreviewState({ clip, index })}
                    onEdit={() => {}}
                    onNewVideo={startNewVideo}
                  />
                )}
              </motion.div>
            )}

            {view === 'results' && (
              <motion.div
                key="v-results"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              >
                <MomentsResults
                  jobId={activeJobId}
                  sessionTitle={sessionTitle}
                  clips={clips}
                  canReedit={canReedit}
                  isDone={!isRunning}
                  cacheBusters={cacheBusters}
                  onPreview={(clip, index) => setPreviewState({ clip, index })}
                  onEdit={(clip) => {
                    setEditingClip(clip);
                    setView('editor');
                    window.scrollTo({ top: 0, behavior: 'instant' });
                  }}
                  onNewVideo={startNewVideo}
                />
              </motion.div>
            )}

            {view === 'editor' && (
              <motion.div
                key="v-editor"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              >
                <ClipEditor
                  clip={editingClip}
                  jobId={activeJobId}
                  fonts={fonts}
                  bgmTracks={bgmTracks}
                  cacheBuster={editingClip ? cacheBusters[editingClip.file] : 0}
                  onBack={() => {
                    setView('results');
                    window.scrollTo({ top: 0, behavior: 'instant' });
                  }}
                  onSave={handleSaveClipEdit}
                  onUploadFont={handleUploadCustomFont}
                />
              </motion.div>
            )}

            {view === 'vault' && (
              <motion.div
                key="v-vault"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              >
                <MyClips
                  sessions={sessions}
                  onOpenSession={handleOpenSession}
                  onDeleteSession={handleDeleteSession}
                  onNewVideo={startNewVideo}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </main>

        <footer className="footer-clean">
          <div
            className="wrap"
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              gap: 10,
            }}
          >
            <span>Tex Clip &middot; AI Video Clipping</span>
            <span>Only clip and share videos you own or have permission to use.</span>
          </div>
        </footer>
      </div>

      {/* Video Preview Modal */}
      <PreviewModal
        clip={previewState?.clip || null}
        clipIndex={previewState?.index || 0}
        jobId={activeJobId}
        canReedit={canReedit}
        cacheBuster={previewState?.clip ? cacheBusters[previewState.clip.file] : 0}
        onClose={() => setPreviewState(null)}
        onEdit={(clip) => {
          setEditingClip(clip);
          setView('editor');
          window.scrollTo({ top: 0, behavior: 'instant' });
        }}
      />

      {/* Minimal Toast Notifications */}
      <div className="toast-stack" aria-live="polite">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 10, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 6, scale: 0.96 }}
              transition={{ duration: 0.18 }}
              className="toast-pill"
            >
              {t.tone === 'error' ? (
                <AlertCircle size={15} color="var(--danger)" />
              ) : t.tone === 'success' ? (
                <CheckCircle2 size={15} color="var(--good)" />
              ) : (
                <Sparkles size={15} color="var(--accent)" />
              )}
              <span>{t.message}</span>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </>
  );
}
