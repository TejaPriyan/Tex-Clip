#!/usr/bin/env python3
"""
app.py - Tex Clip Studio: 2027 AI Stream & Video Clipping Studio Server.

Run:   python app.py
Then open http://127.0.0.1:8765  (it opens automatically).
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import time
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import clipper

IS_CLOUD = bool(os.environ.get("PORT") or os.environ.get("TEXCLIP_PUBLIC"))
HOST = os.environ.get("HOST", "0.0.0.0" if IS_CLOUD else "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
BASE_DIR = Path(__file__).resolve().parent
_DEFAULT_OUT = BASE_DIR / "output"
try:
    _DEFAULT_OUT.mkdir(parents=True, exist_ok=True)
    _probe_w = _DEFAULT_OUT / ".write_test"
    _probe_w.write_text("ok", encoding="utf-8")
    _probe_w.unlink(missing_ok=True)
    OUT = _DEFAULT_OUT
except Exception:
    OUT = Path("/tmp/texclip_output")
    OUT.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR = OUT / "_uploads"
BRANDING_DIR = BASE_DIR / "branding"
FONTS_DIR = BASE_DIR / "fonts"
WEB_DIST = BASE_DIR / "web_dist"

JOBS = {}
RUN_LOCK = threading.Lock()
TRANSCRIBERS = {}
TRANSCRIBER_LOCK = threading.Lock()

ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts", ".flv"}
ALLOWED_FONT_EXTS = {".ttf", ".otf"}
MAX_FONT_BYTES = 25 * 1024 * 1024       # 25 MB
MAX_UPLOAD_BYTES = 8 * 1024 * 1024 * 1024  # 8 GB

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("font/otf", ".otf")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/plain", ".txt")
mimetypes.add_type("application/xml", ".xml")


def _get_shared_transcriber(model_name, log_fn):
    with TRANSCRIBER_LOCK:
        tr = TRANSCRIBERS.get(model_name)
        if tr is None:
            tr = clipper.Transcriber(model_name, None, log_fn)
            TRANSCRIBERS[model_name] = tr
        return tr


def _safe_filename(name: str, fallback: str = "file") -> str:
    base = Path(unquote(name or "")).name
    cleaned = re.sub(r"[^\w.\- ]+", "_", base).strip(" .")
    return cleaned or fallback


def _probe_local_video_details(path: Path) -> dict:
    r = clipper.run_cmd([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate",
        "-of", "json", str(path),
    ])
    if r.returncode != 0:
        raise clipper.ClipperError("Could not inspect uploaded video file. Make sure it is a valid video.")
    j = json.loads(r.stdout)
    dur = float(j.get("format", {}).get("duration") or 0.0)
    streams = j.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not vstream:
        raise clipper.ClipperError("No video track found in the uploaded file.")
    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    fps = 30
    try:
        raw_fps = str(vstream.get("avg_frame_rate") or "30/1")
        parts = raw_fps.split("/")
        val = float(parts[0]) / float(parts[1]) if len(parts) == 2 and float(parts[1]) else float(parts[0])
        fps = int(round(val)) if val > 0 else 30
    except Exception:
        fps = 30
    return {
        "duration": round(dur, 1),
        "duration_fmt": clipper.fmt_time(dur) if dur > 0 else "",
        "width": width,
        "height": height,
        "fps": fps,
        "has_audio": has_audio,
    }


def _make_upload_thumb(video_path: Path, thumb_path: Path, dur: float) -> bool:
    ts = min(max(dur * 0.18, 0.5), max(dur - 0.5, 0.0)) if dur > 1.0 else 0.0
    r = clipper.run_cmd([
        "ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{ts:.2f}",
        "-i", str(video_path), "-frames:v", "1",
        "-vf", "scale='min(720,iw)':-2", "-q:v", "3", str(thumb_path),
    ])
    return r.returncode == 0 and thumb_path.is_file() and thumb_path.stat().st_size > 0


def _enrich_clip(c: dict) -> dict:
    """Ensure every clip (including older saved sessions) has end timestamp and human-readable why_interesting."""
    out = dict(c)
    if not out.get("source_end_time"):
        s = float(out.get("source_start") or 0.0)
        ln = float(out.get("length") or 0.0)
        out["source_end"] = round(s + ln, 1)
        out["source_end_time"] = clipper.fmt_time(s + ln)
    if not out.get("why_interesting"):
        vr = float(out.get("viral_rating") or clipper.viral_rating_10(out.get("score", 0.0)))
        out["why_interesting"] = clipper.build_moment_description(out.get("reasons") or [], vr, out.get("text", ""))
    return out


def _list_history(limit: int = 24) -> list:
    if not OUT.is_dir():
        return []
    entries = []
    for d in OUT.iterdir():
        if not d.is_dir() or d.name.startswith("_") or not re.fullmatch(r"[a-f0-9]{32}", d.name):
            continue
        cpath = d / "clips.json"
        if not cpath.is_file():
            continue
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            clips = data.get("clips") or []
            if not clips:
                continue
            stat = cpath.stat()
            streamers = []
            for c in clips:
                s = (c.get("streamer") or "").strip()
                if s and s not in streamers:
                    streamers.append(s)
            top_clip = max(clips, key=lambda c: float(c.get("viral_rating") or c.get("score") or 0.0))
            thumb = top_clip.get("thumb") or next((c.get("thumb") for c in clips if c.get("thumb")), None)
            entries.append({
                "id": d.name,
                "title": data.get("title") or top_clip.get("video_title") or "Untitled Session",
                "created_at": int(stat.st_mtime),
                "clip_count": len(clips),
                "streamers": streamers[:5],
                "top_viral_rating": top_clip.get("viral_rating") or clipper.viral_rating_10(top_clip.get("score", 0.0)),
                "preview_thumb": f"/files/{d.name}/{thumb}" if thumb else "",
                "can_reedit": (d / "job_state.json").is_file(),
            })
        except Exception:
            continue
    entries.sort(key=lambda x: x["created_at"], reverse=True)
    return entries[:limit]


def run_job(job_id, params):
    job = JOBS[job_id]
    jlock = job["lock"]
    with RUN_LOCK:
        job["state"] = "running"
        try:
            job_dir = OUT / job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            sources = params["sources"]
            labels = params.get("labels", [])
            total_src = len(sources)

            def add_log(msg):
                with jlock:
                    job["log"].append(msg)

            def set_stage(stage_id, detail=""):
                with jlock:
                    job["stage"] = stage_id
                    if detail:
                        job["stage_detail"] = detail

            def update_total_progress():
                with jlock:
                    sts = job["streamers"]
                    job["progress"] = round(sum(s["progress"] for s in sts) / max(len(sts), 1), 1)

            shared_tr = None
            if params["subtitles"]:
                try:
                    set_stage("reading", "Preparing speech analysis engine...")
                    shared_tr = _get_shared_transcriber(params["model"], add_log)
                except Exception as e:
                    add_log(f"WARNING: speech model failed to load ({e}). Making clips WITHOUT captions.")

            def process_one(idx, src, label):
                st = job["streamers"][idx - 1]
                tag = f"[{label or f'S{idx}'}] " if total_src > 1 else ""
                st["state"] = "running"

                def slog(m):
                    add_log(f"{tag}{m}")

                def sprog(p):
                    st["progress"] = round(float(p), 1)
                    update_total_progress()

                def on_clip_ready(clip_entry):
                    with jlock:
                        job["partial_clips"].append(clip_entry)
                        st["clips"] += 1
                        if clip_entry.get("streamer") and not st.get("label"):
                            st["label"] = clip_entry["streamer"]

                try:
                    rep = clipper.make_clips(
                        src, job_dir, params["length"], params["count"],
                        params["start"] or None, params["end"] or None, params["model"],
                        params["language"] or None, params["subtitles"], params["layout"],
                        params["max_height"], params["cookies"] or None,
                        font=params["font"] or None,
                        keywords=params["keywords"],
                        hook=params["hook"], effects=params["effects"],
                        auto_hook_title=params["auto_hook"], music_remove=params["music_remove"],
                        manual_clip=params["manual_clip"], sfx=params["sfx"],
                        censor=params["censor"], use_cache=params["use_cache"],
                        watermark=params["watermark"], caption_style=params["caption_style"],
                        logo_corner=params["logo_corner"], cam_size=params["cam_size"],
                        bg_video=params["bg_video"], story_text=params["story_text"],
                        story_pos=params["story_pos"], auto_story=params["auto_story"],
                        emoji_pop=params["emoji_pop"], active_speaker=params["active_speaker"],
                        bgm=params["bgm"], bgm_volume=params["bgm_volume"],
                        file_prefix="clip" if total_src == 1 else f"s{idx:02d}_clip",
                        source_stem="source" if total_src == 1 else f"s{idx:02d}_source",
                        live_window=params["live_window"],
                        streamer_label=label,
                        font_size=params["font_size"],
                        caption_anim=params["caption_anim"],
                        caption_caps=params["caption_caps"],
                        caption_y=params["caption_y"],
                        primary_color=params["primary_color"],
                        active_color=params["active_color"],
                        hot_color=params["hot_color"],
                        outline_width=params["outline_width"],
                        color_grade=params["color_grade"],
                        transition=params["transition"],
                        log=slog,
                        progress=sprog,
                        stage_cb=set_stage,
                        on_clip=on_clip_ready,
                        transcriber=shared_tr,
                    )
                    if rep.get("channel") and not st.get("label"):
                        st["label"] = rep["channel"]
                    st["progress"] = 100.0
                    st["state"] = "done"
                    update_total_progress()
                    return rep, None
                except clipper.ClipperError as e:
                    st["state"], st["error"], st["progress"] = "error", str(e), 100.0
                    slog(f"ERROR: {e}")
                    update_total_progress()
                    return None, str(e)
                except Exception as e:
                    st["state"], st["error"], st["progress"] = "error", f"Unexpected error: {e}", 100.0
                    slog(f"ERROR: {e}")
                    update_total_progress()
                    return None, f"Unexpected error: {e}"

            all_clips = []
            hype_curves = {}
            errors = []
            if total_src == 1:
                rep_1, err_1 = process_one(1, sources[0], labels[0] if labels else "")
                if rep_1:
                    all_clips.extend(rep_1.get("clips", []))
                    if rep_1.get("hype_curve"):
                        hype_curves[rep_1.get("channel") or "Stream"] = {
                            "curve": rep_1["hype_curve"],
                            "duration": rep_1.get("duration") or 0.0,
                        }
                if err_1:
                    errors.append(err_1)
            else:
                add_log(f"Launching {total_src} sources in parallel...")
                workers = min(3, total_src)
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = {
                        ex.submit(process_one, idx, src, labels[idx - 1] if idx - 1 < len(labels) else ""): idx
                        for idx, src in enumerate(sources, 1)
                    }
                    for fut in as_completed(futs):
                        rep, err = fut.result()
                        if rep:
                            all_clips.extend(rep.get("clips", []))
                            if rep.get("hype_curve"):
                                hype_curves[rep.get("channel") or f"Stream {futs[fut]}"] = {
                                    "curve": rep["hype_curve"],
                                    "duration": rep.get("duration") or 0.0,
                                }
                        if err:
                            errors.append(err)

            if not all_clips and errors:
                job["state"], job["error"] = "error", "\n\n".join(errors)
                return

            all_clips.sort(key=lambda c: -float(c.get("score", 0.0)))
            title = (
                f"Multi-Source ({total_src} streams)" if total_src > 1
                else (all_clips[0].get("video_title", "Stream") if all_clips else "Stream")
            )
            first_curve = next(iter(hype_curves.values()), {}).get("curve", [])
            combined = {
                "id": job_id,
                "title": title,
                "source": "\n".join(sources),
                "hype_curve": first_curve,
                "hype_curves": hype_curves,
                "clips": all_clips,
            }
            (job_dir / "clips.json").write_text(json.dumps(combined, indent=2, ensure_ascii=False), encoding="utf-8")
            clipper._write_yt_info_txt(job_dir, all_clips)
            job["result"] = combined
            job["stage"] = "preparing"
            job["stage_detail"] = "Your clips are ready."
            job["progress"] = 100.0
            job["state"] = "done"
        except clipper.ClipperError as e:
            job["state"], job["error"] = "error", str(e)
        except Exception as e:
            job["state"], job["error"] = "error", f"Unexpected problem: {e}"


class Handler(BaseHTTPRequestHandler):
    server_version = "TexClipStudio/2027"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        if IS_CLOUD:
            return True
        host = self.headers.get("Host", "").split(":")[0]
        return host in ("127.0.0.1", "localhost", "")

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _send_static_file(self, path: Path, cache_max_age: int = 0, cors: bool = False):
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        if cache_max_age > 0:
            self.send_header("Cache-Control", f"public, max-age={cache_max_age}")
        else:
            self.send_header("Cache-Control", "no-cache")
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename")
        self.end_headers()

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "forbidden"}, 403)
        u = urlparse(self.path)
        p = u.path

        if p == "/health":
            return self._json({"status": "ok", "service": "tex-clip"})

        if p == "/api/status":
            job = JOBS.get(parse_qs(u.query).get("id", [""])[0])
            if not job:
                return self._json({"error": "unknown job"}, 404)
            with job["lock"]:
                payload = {
                    "state": job["state"],
                    "stage": job.get("stage", "reading"),
                    "stage_detail": job.get("stage_detail", "Reading video..."),
                    "progress": job["progress"],
                    "log": job["log"][-240:],
                    "error": job.get("error"),
                    "result": job.get("result"),
                    "streamers": [dict(s) for s in job.get("streamers", [])],
                    "partial_clips": list(job.get("partial_clips", [])),
                }
            return self._json(payload)

        if p == "/api/bgm":
            return self._json({"tracks": clipper.list_bgm_tracks()})

        if p == "/api/fonts":
            return self._json({"fonts": clipper.list_available_fonts()})

        if p == "/api/history":
            return self._json({"sessions": _list_history()})

        if p == "/api/system":
            return self._json({
                "fonts": clipper.list_available_fonts(),
                "bgm": clipper.list_bgm_tracks(),
                "sessions": _list_history(),
                "output_dir": str(OUT.resolve()),
                "is_cloud": IS_CLOUD,
            })

        m_job = re.fullmatch(r"/api/job/([a-f0-9]{32})", p)
        if m_job:
            jid = m_job.group(1)
            jdir = OUT / jid
            cpath = jdir / "clips.json"
            if not cpath.is_file():
                return self._json({"error": "session not found"}, 404)
            try:
                data = json.loads(cpath.read_text(encoding="utf-8"))
                data["id"] = jid
                data["can_reedit"] = (jdir / "job_state.json").is_file()
                data["clips"] = [_enrich_clip(c) for c in (data.get("clips") or [])]
                return self._json(data)
            except Exception as e:
                return self._json({"error": f"Could not load session: {e}"}, 500)

        if p.startswith("/branding/"):
            rel = unquote(p[len("/branding/"):]).lstrip("/")
            if ".." in rel or "\\" in rel:
                return self._json({"error": "forbidden"}, 403)
            target = (BRANDING_DIR / rel).resolve()
            if not target.is_relative_to(BRANDING_DIR.resolve()):
                return self._json({"error": "forbidden"}, 403)
            return self._send_static_file(target, cache_max_age=3600)

        if p.startswith("/fonts/"):
            fname = Path(unquote(p[len("/fonts/"):])).name
            if not re.fullmatch(r"[\w.\- ]+\.(?:ttf|otf)", fname, flags=re.I):
                return self._json({"error": "not found"}, 404)
            return self._send_static_file(FONTS_DIR / fname, cache_max_age=86400, cors=True)

        if p.startswith("/uploads/"):
            fname = Path(unquote(p[len("/uploads/"):])).name
            if not re.fullmatch(r"[\w.\-]+\.(?:jpg|jpeg|png|webp)", fname, flags=re.I):
                return self._json({"error": "not found"}, 404)
            return self._send_static_file(UPLOADS_DIR / fname, cache_max_age=3600)

        if p.startswith("/files/"):
            return self._file(u)

        # Serve compiled React Studio SPA from web_dist/
        if WEB_DIST.is_dir():
            if p == "/" or p == "":
                return self._send_static_file(WEB_DIST / "index.html", cache_max_age=0)
            rel = unquote(p.lstrip("/"))
            if ".." not in rel:
                candidate = (WEB_DIST / rel).resolve()
                if candidate.is_relative_to(WEB_DIST.resolve()) and candidate.is_file():
                    max_age = 86400 if "/assets/" in p else 0
                    return self._send_static_file(candidate, cache_max_age=max_age)
            # SPA fallback
            if not p.startswith("/api/"):
                return self._send_static_file(WEB_DIST / "index.html", cache_max_age=0)

        return self._json({"error": "Frontend build missing. Run npm run build in frontend/"}, 404)

    def _file(self, u):
        m = re.fullmatch(r"/files/([a-f0-9]{32})/([\w\-.]+\.(?:mp4|zip|jpg|jpeg|png|ass|txt|json))", u.path)
        path = (OUT / m.group(1) / m.group(2)) if m else None
        if m and m.group(2) == "all_clips.zip" and (OUT / m.group(1)).is_dir() and not path.is_file():
            job_dir = OUT / m.group(1)
            zip_files = (
                sorted(job_dir.glob("*clip_*.mp4"))
                + sorted(job_dir.glob("*clip_*.ass"))
                + sorted(job_dir.glob("*clip_*_thumb.jpg"))
                + [job_dir / fp for fp in ("clips.json", "youtube_upload_info.txt") if (job_dir / fp).is_file()]
            )
            if zip_files:
                tmp_zip = job_dir / "all_clips.zip.tmp"
                with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                    for fp in zip_files:
                        zf.write(fp, fp.name)
                tmp_zip.replace(path)
        if not path or not path.is_file():
            return self._json({"error": "not found"}, 404)
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if rng and (rng.group(1) or rng.group(2)):
            if rng.group(1):
                start = int(rng.group(1))
                end = int(rng.group(2)) if rng.group(2) else size - 1
            else:
                start = max(size - int(rng.group(2)), 0)
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        fallback_mime = {
            ".zip": "application/zip",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".ass": "text/plain; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }.get(path.suffix.lower(), "video/mp4")
        ctype = mimetypes.guess_type(path.name)[0] or fallback_mime
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if parse_qs(u.query).get("dl"):
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _handle_video_upload(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            return self._json({"error": "Invalid Content-Length"}, 400)
        if length <= 0 or length > MAX_UPLOAD_BYTES:
            return self._json({"error": "File is empty or exceeds 8 GB limit."}, 400)
        raw_name = _safe_filename(self.headers.get("X-Filename", "upload.mp4"), "upload.mp4")
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTS:
            return self._json({"error": f"Unsupported video format '{ext}'. Use MP4, MOV, MKV, or WEBM."}, 400)

        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        uid = uuid.uuid4().hex[:12]
        stem = re.sub(r"[^\w\-]+", "_", Path(raw_name).stem)[:42] or "video"
        dest = UPLOADS_DIR / f"{uid}_{stem}{ext}"
        try:
            remaining = length
            with open(dest, "wb") as out_f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    out_f.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                dest.unlink(missing_ok=True)
                return self._json({"error": "Upload interrupted before completion."}, 400)

            details = _probe_local_video_details(dest)
            thumb_name = f"{uid}_thumb.jpg"
            thumb_ok = _make_upload_thumb(dest, UPLOADS_DIR / thumb_name, details["duration"])
            return self._json({
                "path": str(dest.resolve()),
                "name": raw_name,
                "title": Path(raw_name).stem,
                "channel": "Uploaded Video",
                "is_live": False,
                "is_local": True,
                "size_bytes": dest.stat().st_size,
                "thumbnail": f"/uploads/{thumb_name}" if thumb_ok else "",
                **details,
            })
        except clipper.ClipperError as e:
            dest.unlink(missing_ok=True)
            return self._json({"error": str(e)}, 400)
        except Exception as e:
            dest.unlink(missing_ok=True)
            return self._json({"error": f"Upload failed: {e}"}, 500)

    def _handle_font_upload(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (ValueError, TypeError):
            return self._json({"error": "Invalid Content-Length"}, 400)
        if length <= 0 or length > MAX_FONT_BYTES:
            return self._json({"error": "Font file must be between 1 KB and 25 MB."}, 400)
        raw_name = _safe_filename(self.headers.get("X-Filename", "custom.ttf"), "custom.ttf")
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_FONT_EXTS:
            return self._json({"error": "Only .ttf and .otf font files are supported."}, 400)

        data = self.rfile.read(length)
        if len(data) < 64 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
            return self._json({"error": "That file does not appear to be a valid TrueType or OpenType font."}, 400)

        FONTS_DIR.mkdir(parents=True, exist_ok=True)
        clean_file = re.sub(r"[^\w.\-]+", "_", Path(raw_name).stem)[:48] + ext
        dest = FONTS_DIR / clean_file
        dest.write_bytes(data)
        try:
            from PIL import ImageFont
            f = ImageFont.truetype(str(dest), 32)
            fam = (f.getname()[0] or "").strip()
            if not fam:
                raise ValueError("Could not read font family name")
        except Exception as e:
            dest.unlink(missing_ok=True)
            return self._json({"error": f"Invalid font file: {e}"}, 400)

        fonts = clipper.list_available_fonts()
        added = next((x for x in fonts if x["name"].lower() == fam.lower()), None)
        return self._json({"font": added, "fonts": fonts})

    def do_DELETE(self):
        if not self._host_ok():
            return self._json({"error": "forbidden"}, 403)
        path = urlparse(self.path).path
        m = re.fullmatch(r"/api/job/([a-f0-9]{32})", path)
        if m:
            jid = m.group(1)
            jdir = OUT / jid
            if jdir.is_dir():
                try:
                    shutil.rmtree(jdir)
                    JOBS.pop(jid, None)
                    return self._json({"ok": True})
                except Exception as e:
                    return self._json({"error": str(e)}, 500)
            return self._json({"error": "not found"}, 404)
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._host_ok():
            return self._json({"error": "forbidden"}, 403)
        path = urlparse(self.path).path

        if path == "/api/upload":
            return self._handle_video_upload()
        if path == "/api/upload-font":
            return self._handle_font_upload()

        if path not in ("/api/start", "/api/reedit", "/api/probe", "/api/open-folder", "/api/delete-font"):
            return self._json({"error": "not found"}, 404)
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._json({"error": "bad request"}, 400)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except (ValueError, TypeError):
            return self._json({"error": "bad request"}, 400)

        if path == "/api/delete-font":
            fname = Path(str(body.get("file", ""))).name
            target = FONTS_DIR / fname
            if not fname or not target.is_file():
                return self._json({"error": "Font not found"}, 404)
            fam = clipper._inspect_ttf_family(target)
            if fam in clipper.CURATED_FONT_META:
                return self._json({"error": "Built-in studio fonts cannot be deleted."}, 400)
            target.unlink(missing_ok=True)
            return self._json({"ok": True, "fonts": clipper.list_available_fonts()})

        if path == "/api/open-folder":
            OUT.mkdir(parents=True, exist_ok=True)
            jid = str(body.get("job_id", "")).strip()
            target = (OUT / jid) if (re.fullmatch(r"[a-f0-9]{32}", jid) and (OUT / jid).is_dir()) else OUT
            try:
                if hasattr(os, "startfile"):
                    os.startfile(str(target))
            except Exception as e:
                return self._json({"error": str(e)}, 500)
            return self._json({"ok": True, "path": str(target)})

        if path == "/api/probe":
            src = str(body.get("source", "")).strip()
            cookies = body.get("cookies") if body.get("cookies") in ("chrome", "edge", "firefox") else None
            if not src:
                return self._json({"error": "Paste a link or upload a video first."}, 400)
            try:
                info = clipper.probe_source_info(src, cookies_browser=cookies)
                info["is_local"] = info.get("live_status") == "local"
                if info.get("elapsed_live_s"):
                    info["elapsed_live_fmt"] = clipper.fmt_time(info["elapsed_live_s"])
                if info.get("duration"):
                    info["duration_fmt"] = clipper.fmt_time(info["duration"])
                # Generate local video thumbnail if missing
                if info["is_local"] and not info.get("thumbnail"):
                    local_p = Path(src.strip('"'))
                    if local_p.is_file():
                        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                        tname = f"probe_{uuid.uuid4().hex[:10]}.jpg"
                        if _make_upload_thumb(local_p, UPLOADS_DIR / tname, float(info.get("duration") or 0)):
                            info["thumbnail"] = f"/uploads/{tname}"
                return self._json(info)
            except clipper.ClipperError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                return self._json({"error": f"Inspect failed: {e}"}, 500)

        if path == "/api/reedit":
            job_id = str(body.get("job_id", "")).strip()
            clip_file = str(body.get("file", "")).strip()
            if not re.fullmatch(r"[a-f0-9]{32}", job_id) or not re.fullmatch(r"[\w\-.]+\.mp4", clip_file):
                return self._json({"error": "invalid clip reference"}, 400)
            job_dir = OUT / job_id
            if not job_dir.is_dir():
                return self._json({"error": "job not found"}, 404)
            overrides = {}
            for str_k, limit in (("story_text", 90), ("hook", 60), ("font", 64), ("bgm", 120),
                                 ("primary_color", 12), ("active_color", 12), ("hot_color", 12)):
                if str_k in body:
                    overrides[str_k] = str(body.get(str_k, ""))[:limit].strip()
            if "story_pos" in body and body.get("story_pos") in clipper.VALID_STORY_POS:
                overrides["story_pos"] = body.get("story_pos")
            if "layout" in body and body.get("layout") in clipper.VALID_LAYOUTS:
                overrides["layout"] = body.get("layout")
            if "caption_style" in body and body.get("caption_style") in clipper.VALID_CAPTION_STYLES:
                overrides["caption_style"] = body.get("caption_style")
            if "caption_anim" in body and body.get("caption_anim") in clipper.VALID_CAPTION_ANIMS:
                overrides["caption_anim"] = body.get("caption_anim")
            if "color_grade" in body and body.get("color_grade") in clipper.VALID_COLOR_GRADES:
                overrides["color_grade"] = body.get("color_grade")
            if "transition" in body and body.get("transition") in clipper.VALID_TRANSITIONS:
                overrides["transition"] = body.get("transition")
            for bool_k in ("emoji_pop", "active_speaker", "caption_caps", "with_subs"):
                if bool_k in body:
                    overrides[bool_k] = bool(body.get(bool_k))
            for int_k in ("font_size", "caption_y", "outline_width"):
                if int_k in body:
                    try:
                        overrides[int_k] = int(body.get(int_k))
                    except (ValueError, TypeError):
                        pass
            for flt_k in ("bgm_volume", "trim_start_delta", "trim_end_delta"):
                if flt_k in body:
                    try:
                        overrides[flt_k] = float(body.get(flt_k))
                    except (ValueError, TypeError):
                        pass
            try:
                with RUN_LOCK:
                    updated = clipper.reedit_clip(job_dir, clip_file, overrides)
            except clipper.ClipperError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                return self._json({"error": f"Re-edit failed: {e}"}, 500)
            mem_job = JOBS.get(job_id)
            if mem_job and mem_job.get("result"):
                for c in mem_job["result"].get("clips", []):
                    if c.get("file") == clip_file:
                        c.update(updated)
                        break
            return self._json({"clip": updated})

        # /api/start
        try:
            valid_layouts = clipper.VALID_LAYOUTS
            raw_sources = body.get("sources")
            if isinstance(raw_sources, list):
                sources = [str(x).strip() for x in raw_sources if str(x).strip()][:10]
            else:
                sources = [ln.strip() for ln in str(body.get("source", "")).splitlines() if ln.strip()][:10]
            raw_labels = body.get("labels") if isinstance(body.get("labels"), list) else []
            labels = [str(raw_labels[i]).strip()[:48] if i < len(raw_labels) else "" for i in range(len(sources))]

            base_layout = body.get("layout") if body.get("layout") in valid_layouts else "auto"
            cam_pos = str(body.get("cam_pos", "auto")).strip().lower()
            if base_layout in ("split", "pip") and cam_pos in ("tl", "ml", "bl", "tr", "mr", "br"):
                effective_layout = f"{base_layout}-{cam_pos}"
            else:
                effective_layout = base_layout

            params = {
                "sources": sources,
                "labels": labels,
                "live_window": min(max(float(body.get("live_window", 3600)), 180), 7200),
                "length": min(max(float(body.get("length", 35)), 10), 180),
                "count": min(max(int(body.get("count", 5)), 1), 20),
                "start": str(body.get("start", "")).strip(),
                "end": str(body.get("end", "")).strip(),
                "model": body.get("model") if body.get("model") in ("tiny", "base", "small", "medium") else "base",
                "language": str(body.get("language", ""))[:5],
                "max_height": int(body.get("max_height") or 1080) if int(body.get("max_height") or 1080) in (720, 1080, 1440, 2160) else 1080,
                "subtitles": bool(body.get("subtitles", True)),
                "layout": effective_layout,
                "cookies": body.get("cookies") if body.get("cookies") in ("chrome", "edge", "firefox") else "",
                "hook": str(body.get("hook", ""))[:60].strip(),
                "story_text": str(body.get("story_text", ""))[:90].strip(),
                "story_pos": body.get("story_pos") if body.get("story_pos") in clipper.VALID_STORY_POS else "auto",
                "auto_story": bool(body.get("auto_story", True)),
                "effects": bool(body.get("effects", True)),
                "emoji_pop": bool(body.get("emoji_pop", True)),
                "auto_hook": bool(body.get("auto_hook", False)),
                "music_remove": bool(body.get("music_remove", False)),
                "sfx": bool(body.get("sfx", True)),
                "active_speaker": bool(body.get("active_speaker", False)),
                "censor": bool(body.get("censor", False)),
                "manual_clip": bool(body.get("manual_clip", False)),
                "use_cache": bool(body.get("use_cache", True)),
                "watermark": str(body.get("watermark", ""))[:40].strip(),
                "font": str(body.get("font", "Montserrat"))[:64].strip(),
                "font_size": min(max(int(body.get("font_size", 84)), 48), 124),
                "caption_style": body.get("caption_style") if body.get("caption_style") in clipper.VALID_CAPTION_STYLES else "editorial",
                "caption_anim": body.get("caption_anim") if body.get("caption_anim") in clipper.VALID_CAPTION_ANIMS else "pop",
                "caption_caps": bool(body.get("caption_caps", True)),
                "caption_y": min(max(int(body.get("caption_y", 480)), 220), 960),
                "primary_color": str(body.get("primary_color", ""))[:12].strip(),
                "active_color": str(body.get("active_color", ""))[:12].strip(),
                "hot_color": str(body.get("hot_color", ""))[:12].strip(),
                "outline_width": min(max(int(body.get("outline_width", 7)), 0), 16),
                "color_grade": body.get("color_grade") if body.get("color_grade") in clipper.VALID_COLOR_GRADES else "vivid",
                "transition": body.get("transition") if body.get("transition") in clipper.VALID_TRANSITIONS else "none",
                "keywords": str(body.get("keywords", ""))[:240].strip(),
                "logo_corner": body.get("logo_corner") if body.get("logo_corner") in ("tl", "tr", "bl", "br", "none") else "tl",
                "cam_size": body.get("cam_size") if body.get("cam_size") in ("small", "medium", "wide") else "medium",
                "bg_video": str(body.get("bg_video", "")).strip().strip('"'),
                "bgm": str(body.get("bgm", "")).strip(),
                "bgm_volume": min(max(float(body.get("bgm_volume", 0.18)), 0.04), 0.45),
            }
        except (ValueError, TypeError):
            return self._json({"error": "bad request"}, 400)
        if not params["sources"]:
            return self._json({"error": "Paste a YouTube/Twitch link or upload a video first."}, 400)
        job_id = uuid.uuid4().hex
        JOBS[job_id] = {
            "state": "queued",
            "stage": "reading",
            "stage_detail": "Reading video...",
            "progress": 0,
            "log": ["Starting video analysis..."],
            "lock": threading.Lock(),
            "partial_clips": [],
            "streamers": [
                {
                    "idx": i + 1,
                    "source": src,
                    "label": labels[i] or f"Source {i + 1}",
                    "state": "queued",
                    "progress": 0.0,
                    "clips": 0,
                    "error": "",
                }
                for i, src in enumerate(sources)
            ],
        }
        threading.Thread(target=run_job, args=(job_id, params), daemon=True).start()
        self._json({"id": job_id})


def main():
    OUT.mkdir(exist_ok=True)
    FONTS_DIR.mkdir(exist_ok=True)
    url = f"http://{HOST}:{PORT}"
    try:
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Tex Clip Studio is already running at {url} - opening it in your browser...")
        webbrowser.open(url)
        return
    print(f"Tex Clip is running at {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
    if not IS_CLOUD and not os.environ.get("TEXCLIP_NO_BROWSER") and "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
