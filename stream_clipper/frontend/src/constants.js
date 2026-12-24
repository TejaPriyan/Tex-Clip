export const ANALYSIS_STAGES = [
  { id: 'reading', label: 'Reading video', desc: 'Fetching video stream and metadata' },
  { id: 'analyzing', label: 'Analyzing content', desc: 'Scanning audio energy and visual pacing' },
  { id: 'finding', label: 'Finding interesting moments', desc: 'Transcribing speech and ranking highlights' },
  { id: 'generating', label: 'Generating clips', desc: 'Reframing 9:16 clips and burning captions' },
  { id: 'preparing', label: 'Preparing previews', desc: 'Creating thumbnails and download links' },
];

export const CAPTION_STYLES = [
  {
    id: 'editorial',
    name: 'Editorial Gold',
    primary: '#FFFFFF',
    active: '#E8B347',
    hot: '#F26B5B',
    outline: 6,
  },
  {
    id: 'hormozi',
    name: 'Bold Punch',
    primary: '#FFFFFF',
    active: '#FFD84D',
    hot: '#FF453A',
    outline: 9,
  },
  {
    id: 'cinema',
    name: 'Cinema Pill',
    primary: '#FAF9F6',
    active: '#E8B86D',
    hot: '#E07A5F',
    outline: 4,
    boxed: true,
  },
  {
    id: 'monochrome',
    name: 'Minimal White',
    primary: '#D4D4D8',
    active: '#FFFFFF',
    hot: '#E8B347',
    outline: 6,
  },
];

export const FRAMING_OPTIONS = [
  { id: 'auto', name: 'Auto Smart', desc: 'Best fit automatically' },
  { id: 'split', name: 'Streamer Split', desc: 'Facecam top, video below' },
  { id: 'frame', name: 'Cinema Frame', desc: 'Full 16:9 with border' },
  { id: 'blur', name: 'Blur Fill', desc: '16:9 with blurred edges' },
  { id: 'smart-crop', name: 'Full Screen', desc: 'Tracks speaker in 9:16' },
  { id: 'podcast', name: 'Podcast 50/50', desc: '2 speakers top & bottom' },
];

export const CAM_POSITIONS = [
  { id: 'auto', label: 'Auto Detect' },
  { id: 'tl', label: 'Top-Left' },
  { id: 'ml', label: 'Mid-Left' },
  { id: 'bl', label: 'Bottom-Left' },
  { id: 'tr', label: 'Top-Right' },
  { id: 'mr', label: 'Mid-Right' },
  { id: 'br', label: 'Bottom-Right' },
];

export const CAPTION_POSITIONS = [
  { id: 'low', label: 'Lower', y: 320 },
  { id: 'standard', label: 'Standard', y: 480 },
  { id: 'center', label: 'Center', y: 740 },
];

export const HEADLINE_POSITIONS = [
  { id: 'auto', label: 'Auto' },
  { id: 'top', label: 'Top' },
  { id: 'upper', label: 'Upper' },
  { id: 'middle', label: 'Center' },
  { id: 'lower', label: 'Lower' },
];

export const CAPTION_ANIMS = [
  { id: 'pop', name: 'Pop' },
  { id: 'slide', name: 'Slide Up' },
  { id: 'karaoke', name: 'Highlight' },
  { id: 'fade', name: 'Fade' },
];

export const DEFAULT_PREFS = {
  count: 5,
  length: 35,
  language: '',
  subtitles: true,
  font: 'Montserrat',
  caption_style: 'editorial',
  caption_caps: true,
  caption_y: 480,
  primary_color: '',
  active_color: '',
  hot_color: '',
  story_text: '',
  layout: 'auto',
  cam_pos: 'auto',
};

export const PREFS_KEY = 'texclip_prefs_v3';

export function resolvePalette(styleId, custom = {}) {
  const base = CAPTION_STYLES.find((s) => s.id === styleId) || CAPTION_STYLES[0];
  return {
    primary: custom.primary_color || base.primary,
    active: custom.active_color || base.active,
    hot: custom.hot_color || base.hot,
    boxed: Boolean(base.boxed),
    outline: base.outline,
  };
}

export function isValidUrlOrVideo(input) {
  const s = (input || '').trim();
  if (!s) return { ok: false, reason: 'Paste a YouTube link or upload a video to begin.' };
  if (/[\\/]/.test(s) && /\.(mp4|mov|mkv|webm|avi|m4v|ts|flv)$/i.test(s.replace(/"/g, ''))) {
    return { ok: true, isUrl: false, normalized: s };
  }
  const candidate = /^(youtube\.com|www\.youtube\.com|youtu\.be|m\.youtube\.com|twitch\.tv|www\.twitch\.tv)\//i.test(s)
    ? `https://${s}`
    : s;
  if (/^https?:\/\//i.test(candidate)) {
    try {
      const u = new URL(candidate);
      if (!u.hostname || !u.hostname.includes('.')) {
        return { ok: false, reason: 'Please enter a valid video URL (for example, youtube.com/watch?v=...).' };
      }
      return { ok: true, isUrl: true, normalized: candidate };
    } catch {
      return { ok: false, reason: 'That link does not look like a valid URL. Please check and try again.' };
    }
  }
  return { ok: false, reason: 'Please enter a valid YouTube link (starting with https://) or upload a video file.' };
}

export function cleanClipTitle(clip, idx = 0) {
  const raw = (clip?.story_text || clip?.hook || '').trim();
  if (raw && raw.toUpperCase() !== 'WAIT FOR IT...') return raw;
  if (clip?.text) {
    const words = clip.text.trim().split(/\s+/).slice(0, 7).join(' ');
    if (words) return words.length > 52 ? `${words.slice(0, 49)}...` : words;
  }
  return `Highlight Moment #${idx + 1}`;
}

export function formatBytes(bytes) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatRelativeDate(epochSec) {
  if (!epochSec) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - epochSec);
  if (diff < 60) return 'Just now';
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(epochSec * 1000).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}
