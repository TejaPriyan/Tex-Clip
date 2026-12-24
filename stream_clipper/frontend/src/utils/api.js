const loadedFonts = new Set();
const API_BASE_KEY = 'texclip_api_base';

export const BUNDLED_STATIC_FONTS = [
  { name: 'Montserrat', file: 'Montserrat-ExtraBold.ttf', url: '/fonts/Montserrat-ExtraBold.ttf', category: 'Editorial Bold', bundled: true, custom: false },
  { name: 'Bebas Neue', file: 'BebasNeue-Regular.ttf', url: '/fonts/BebasNeue-Regular.ttf', category: 'Cinema Display', bundled: true, custom: false },
  { name: 'Anton', file: 'Anton-Regular.ttf', url: '/fonts/Anton-Regular.ttf', category: 'Viral Impact', bundled: true, custom: false },
  { name: 'Poppins', file: 'Poppins-ExtraBold.ttf', url: '/fonts/Poppins-ExtraBold.ttf', category: 'Modern Studio', bundled: true, custom: false },
  { name: 'Oswald', file: 'Oswald-Bold.ttf', url: '/fonts/Oswald-Bold.ttf', category: 'Broadcast', bundled: true, custom: false },
  { name: 'Playfair Display', file: 'PlayfairDisplay-Bold.ttf', url: '/fonts/PlayfairDisplay-Bold.ttf', category: 'Luxury Serif', bundled: true, custom: false },
  { name: 'Bangers', file: 'Bangers-Regular.ttf', url: '/fonts/Bangers-Regular.ttf', category: 'Comic Hype', bundled: true, custom: false },
  { name: 'Space Grotesk', file: 'SpaceGrotesk-Bold.ttf', url: '/fonts/SpaceGrotesk-Bold.ttf', category: 'Tech Studio', bundled: true, custom: false },
  { name: 'Syne', file: 'Syne-ExtraBold.ttf', url: '/fonts/Syne-ExtraBold.ttf', category: 'Avant-Garde', bundled: true, custom: false },
  { name: 'Rubik', file: 'Rubik-Black.ttf', url: '/fonts/Rubik-Black.ttf', category: 'Punchy Rounded', bundled: true, custom: false },
  { name: 'Outfit', file: 'Outfit-ExtraBold.ttf', url: '/fonts/Outfit-ExtraBold.ttf', category: 'Minimal Pro', bundled: true, custom: false },
];

export function getApiBase() {
  try {
    const saved = (localStorage.getItem(API_BASE_KEY) || '').trim();
    if (saved) return saved.replace(/\/+$/, '');
  } catch {
    // ignore
  }
  const envUrl = (import.meta.env.VITE_API_URL || '').trim();
  return envUrl ? envUrl.replace(/\/+$/, '') : '';
}

export function setApiBase(url) {
  const clean = (url || '').trim().replace(/\/+$/, '');
  try {
    if (clean) localStorage.setItem(API_BASE_KEY, clean);
    else localStorage.removeItem(API_BASE_KEY);
  } catch {
    // ignore
  }
  return clean;
}

export function apiUrl(path) {
  if (!path) return '';
  if (/^https?:\/\//i.test(path)) return path;
  const base = getApiBase();
  return `${base}${path.startsWith('/') ? path : `/${path}`}`;
}

export async function registerFontFaces(fonts = []) {
  for (const f of fonts) {
    if (!f?.url || !f?.name) continue;
    const resolvedUrl = f.url.startsWith('/fonts/') && !f.custom ? f.url : apiUrl(f.url);
    const key = `${f.name}|${resolvedUrl}`;
    if (loadedFonts.has(key)) continue;
    loadedFonts.add(key);
    try {
      const face = new FontFace(f.name, `url("${resolvedUrl}")`, { weight: '100 900' });
      const loaded = await face.load();
      document.fonts.add(loaded);
    } catch {
      // ignore unloadable font gracefully
    }
  }
}

export async function fetchSystem() {
  const res = await fetch(apiUrl('/api/system'));
  if (!res.ok) throw new Error('Backend server is not connected.');
  const ct = res.headers.get('content-type') || '';
  if (!ct.includes('application/json')) throw new Error('Backend server is not connected.');
  return res.json();
}

export async function probeSource(source, cookies = '') {
  const res = await fetch(apiUrl('/api/probe'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source, cookies }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not inspect source');
  return data;
}

export function uploadVideoFile(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiUrl('/api/upload'));
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.min(99, Math.round((e.loaded / e.total) * 100)), e.loaded, e.total);
      }
    };
    xhr.onload = () => {
      try {
        const j = JSON.parse(xhr.responseText || '{}');
        if (xhr.status >= 200 && xhr.status < 300) {
          if (onProgress) onProgress(100, file.size, file.size);
          resolve(j);
        } else {
          reject(new Error(j.error || `Upload failed (${xhr.status})`));
        }
      } catch {
        reject(new Error('Could not reach the video processing backend.'));
      }
    };
    xhr.onerror = () => reject(new Error('Network error while uploading video'));
    xhr.send(file);
  });
}

export async function uploadCustomFont(file) {
  const res = await fetch(apiUrl('/api/upload-font'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/octet-stream',
      'X-Filename': encodeURIComponent(file.name),
    },
    body: file,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Font upload failed');
  return data;
}

export async function deleteCustomFont(file) {
  const res = await fetch(apiUrl('/api/delete-font'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ file }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not remove font');
  return data;
}

export async function startClipJob(payload) {
  const res = await fetch(apiUrl('/api/start'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Failed to start clipping job');
  return data;
}

export async function fetchJobStatus(jobId) {
  const res = await fetch(apiUrl(`/api/status?id=${encodeURIComponent(jobId)}`));
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Failed to check job status');
  return data;
}

export async function reeditClipApi(payload) {
  const res = await fetch(apiUrl('/api/reedit'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Re-render failed');
  return data;
}

export async function fetchHistory() {
  const res = await fetch(apiUrl('/api/history'));
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not load My Clips');
  return data.sessions || [];
}

export async function fetchSessionJob(jobId) {
  const res = await fetch(apiUrl(`/api/job/${encodeURIComponent(jobId)}`));
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not open project');
  return data;
}

export async function deleteSessionJob(jobId) {
  const res = await fetch(apiUrl(`/api/job/${encodeURIComponent(jobId)}`), { method: 'DELETE' });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not delete project');
  return data;
}

export async function openOutputFolder(jobId = '') {
  await fetch(apiUrl('/api/open-folder'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ job_id: jobId }),
  });
}

export async function copyToClipboard(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand('copy');
  ta.remove();
}
