const loadedFonts = new Set();

export async function registerFontFaces(fonts = []) {
  for (const f of fonts) {
    if (!f?.url || !f?.name) continue;
    const key = `${f.name}|${f.url}`;
    if (loadedFonts.has(key)) continue;
    loadedFonts.add(key);
    try {
      const face = new FontFace(f.name, `url("${f.url}")`, { weight: '100 900' });
      const loaded = await face.load();
      document.fonts.add(loaded);
    } catch {
      // ignore unloadable font gracefully
    }
  }
}

export async function fetchSystem() {
  const res = await fetch('/api/system');
  if (!res.ok) throw new Error('Could not connect to Tex Clip Studio backend.');
  return res.json();
}

export async function probeSource(source, cookies = '') {
  const res = await fetch('/api/probe', {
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
    xhr.open('POST', '/api/upload');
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
        reject(new Error('Invalid server response during upload'));
      }
    };
    xhr.onerror = () => reject(new Error('Network error while uploading video'));
    xhr.send(file);
  });
}

export async function uploadCustomFont(file) {
  const res = await fetch('/api/upload-font', {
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
  const res = await fetch('/api/delete-font', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ file }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not remove font');
  return data;
}

export async function startClipJob(payload) {
  const res = await fetch('/api/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Failed to start clipping job');
  return data;
}

export async function fetchJobStatus(jobId) {
  const res = await fetch(`/api/status?id=${encodeURIComponent(jobId)}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Failed to check job status');
  return data;
}

export async function reeditClipApi(payload) {
  const res = await fetch('/api/reedit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Re-render failed');
  return data;
}

export async function fetchHistory() {
  const res = await fetch('/api/history');
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not load Clip Vault');
  return data.sessions || [];
}

export async function fetchSessionJob(jobId) {
  const res = await fetch(`/api/job/${encodeURIComponent(jobId)}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not open session');
  return data;
}

export async function deleteSessionJob(jobId) {
  const res = await fetch(`/api/job/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Could not delete session');
  return data;
}

export async function openOutputFolder(jobId = '') {
  await fetch('/api/open-folder', {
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
