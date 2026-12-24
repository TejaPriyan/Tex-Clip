#!/usr/bin/env python3
"""
clipper.py - turn a long stream / video into short vertical clips with captions.

Free. Runs on your own computer. No API keys, no paid services.

Pipeline
  1. download    yt-dlp                   -> source video (or use a file on your PC)
  2. loudness    ffmpeg + numpy           -> find loud / exciting moments in the WHOLE stream
  3. transcribe  faster-whisper (local)   -> only the best candidate moments (fast)
  4. rank        loudness + speech + excitement words
  5. render      ffmpeg                   -> 9:16 mp4 with burned-in, word-highlight captions

Usage
  python clipper.py "https://www.youtube.com/watch?v=XXXX" --length 35 --count 5
  python clipper.py "https://www.twitch.tv/videos/123456" --length 60 --start 1:00:00 --end 2:00:00
  python clipper.py my_recording.mp4 --length 30
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import importlib.util
import json
import math
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import numpy as np

SR = 16000          # audio sample rate used for analysis
FRAME_SEC = 0.5     # loudness is measured every 0.5 s
_ENC: Optional[List[str]] = None
_STATE_LOCK = threading.Lock()
LOGO_BADGE = Path(__file__).resolve().parent / "branding" / "texclip_badge.png"
LOGO_SRC = Path(__file__).resolve().parent / "branding" / "texclip_profile_photo.png"
BG_DIR = Path(__file__).resolve().parent / "bg_videos"
BGM_DIR = Path(__file__).resolve().parent / "bgm"
FONTS_DIR = Path(__file__).resolve().parent / "fonts"
REACT_DIR = Path(__file__).resolve().parent / "branding" / "reactions"
CAM_SIZES = {"small": (0.22, 0.24), "medium": (0.30, 0.32), "wide": (0.38, 0.40)}
VALID_LAYOUTS = (
    "auto", "split", "split-tl", "split-ml", "split-bl", "split-tr", "split-mr", "split-br",
    "pip", "pip-tl", "pip-ml", "pip-bl", "pip-tr", "pip-mr", "pip-br",
    "blur", "frame", "crop", "smart-crop", "podcast", "sludge",
)
VALID_STORY_POS = ("auto", "top", "upper", "middle", "lower")
VALID_CAPTION_STYLES = (
    "editorial", "hormozi", "cinema", "monochrome", "ember", "ice",
    "yellow", "green", "cyan", "custom",
)
VALID_CAPTION_ANIMS = ("pop", "slam", "slide", "fade", "karaoke")
VALID_COLOR_GRADES = ("vivid", "cinema", "crisp", "moody", "natural")
VALID_TRANSITIONS = ("none", "fade", "flash")

CURATED_FONT_META = {
    "Montserrat": {"category": "Editorial Bold", "tagline": "Crisp geometric creator standard"},
    "Anton": {"category": "Viral Impact", "tagline": "Tall punchy headlines for Shorts"},
    "Bebas Neue": {"category": "Cinema Display", "tagline": "Tight architectural uppercase"},
    "Poppins": {"category": "Modern Studio", "tagline": "Clean rounded geometric sans"},
    "Oswald": {"category": "Broadcast", "tagline": "Sharp condensed broadcast news"},
    "Bangers": {"category": "Comic Hype", "tagline": "Expressive high-energy reactions"},
    "Space Grotesk": {"category": "Tech Studio", "tagline": "Precision neo-grotesk display"},
    "Syne": {"category": "Avant-Garde", "tagline": "Wide 2027 editorial studio look"},
    "Rubik": {"category": "Punchy Rounded", "tagline": "Chunky high-readability captions"},
    "Playfair Display": {"category": "Luxury Serif", "tagline": "Documentary & cinematic stories"},
    "Outfit": {"category": "Minimal Pro", "tagline": "Balanced modern studio sans"},
}

SYSTEM_FONTS = [
    {"name": "Arial", "file": "", "category": "System Sans", "tagline": "Universal clean fallback", "custom": False, "bundled": False},
    {"name": "Impact", "file": "", "category": "System Bold", "tagline": "Classic heavy condensed", "custom": False, "bundled": False},
    {"name": "Bahnschrift", "file": "", "category": "System Tech", "tagline": "Precision DIN geometric", "custom": False, "bundled": False},
    {"name": "Georgia", "file": "", "category": "System Serif", "tagline": "Editorial classic serif", "custom": False, "bundled": False},
    {"name": "Nirmala UI", "file": "", "category": "Indic Script", "tagline": "Telugu, Hindi & Tamil support", "custom": False, "bundled": False},
]


def _inspect_ttf_family(font_path: Path) -> str:
    """Read the exact internal TrueType/OpenType family name so libass matches it 1:1."""
    try:
        from PIL import ImageFont
        f = ImageFont.truetype(str(font_path), 32)
        fam = f.getname()[0]
        if fam and fam.strip():
            return fam.strip()
    except Exception:
        pass
    stem = re.sub(r"[-_](Regular|Bold|ExtraBold|Black|SemiBold|Medium|Light|Italic)$", "", font_path.stem, flags=re.I)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem).replace("_", " ").replace("-", " ").strip() or font_path.stem


def list_available_fonts() -> List[Dict]:
    """List bundled studio fonts, user-uploaded fonts in fonts/, and curated system fonts."""
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    items: List[Dict] = []
    seen = set()
    for ext in ("*.ttf", "*.otf"):
        for p in sorted(FONTS_DIR.glob(ext)):
            if not p.is_file():
                continue
            fam = _inspect_ttf_family(p)
            key = fam.lower()
            if key in seen:
                continue
            seen.add(key)
            meta = CURATED_FONT_META.get(fam)
            items.append({
                "name": fam,
                "file": p.name,
                "url": f"/fonts/{p.name}",
                "category": meta["category"] if meta else "Custom Upload",
                "tagline": meta["tagline"] if meta else "Uploaded custom typeface",
                "custom": meta is None,
                "bundled": meta is not None,
            })
    items.sort(key=lambda x: (0 if x["custom"] else 1, x["name"].lower()))
    for sf in SYSTEM_FONTS:
        if sf["name"].lower() not in seen:
            items.append(dict(sf))
    return items


def _hex_to_ass(hex_color: str, fallback: str) -> str:
    """Convert #RRGGBB into ASS &H00BBGGRR& color syntax."""
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if re.fullmatch(r"[0-9a-fA-F]{6}", s):
        rr, gg, bb = s[0:2], s[2:4], s[4:6]
        return f"&H00{bb.upper()}{gg.upper()}{rr.upper()}&"
    return fallback


def _grade_filter(color_grade: str) -> str:
    """Return FFmpeg video color grading filter fragment for the chosen studio preset."""
    return {
        "vivid": "eq=saturation=1.12:contrast=1.04",
        "cinema": "eq=contrast=1.08:saturation=0.95:gamma_r=1.03:gamma_b=0.97,unsharp=3:3:0.35",
        "crisp": "eq=contrast=1.05:saturation=1.06,unsharp=5:5:0.45",
        "moody": "eq=contrast=1.12:brightness=-0.03:saturation=0.88",
        "natural": "null",
    }.get(color_grade or "vivid", "eq=saturation=1.12:contrast=1.04")


def _fontsdir_filter_arg() -> str:
    """Return properly escaped fontsdir argument for FFmpeg libass filter if custom fonts exist."""
    try:
        if FONTS_DIR.is_dir() and (any(FONTS_DIR.glob("*.ttf")) or any(FONTS_DIR.glob("*.otf"))):
            esc_dir = str(FONTS_DIR.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
            return f":fontsdir='{esc_dir}'"
    except Exception:
        pass
    return ""


def _downsample_curve(arr: np.ndarray, points: int = 84) -> List[float]:
    """Compress hype curve into [0..1] normalized points for the interactive studio waveform."""
    if arr is None or len(arr) == 0:
        return []
    n = len(arr)
    if n <= points:
        vals = arr.astype(np.float32)
    else:
        idx = np.linspace(0, n, points + 1, dtype=int)
        vals = np.array([float(np.max(arr[idx[i]:max(idx[i] + 1, idx[i + 1])])) for i in range(points)], dtype=np.float32)
    lo = float(np.percentile(vals, 5))
    hi = float(np.percentile(vals, 98))
    span = max(hi - lo, 1e-3)
    norm = np.clip((vals - lo) / span, 0.04, 1.0)
    return [round(float(v), 3) for v in norm]


def list_bgm_tracks() -> List[str]:
    """Return sorted audio filenames available in the local bgm/ folder."""
    try:
        BGM_DIR.mkdir(parents=True, exist_ok=True)
        found: List[str] = []
        for ext in ("*.mp3", "*.wav", "*.m4a", "*.aac", "*.ogg"):
            found.extend(p.name for p in BGM_DIR.glob(ext) if p.is_file())
        return sorted(set(found))
    except Exception:
        return []

# Words that usually show up when a streamer is reacting to something wild.
# Add your own with --keywords "word1,word2".
EXCITE_WORDS = {
    "wow", "omg", "wtf", "bruh", "bro", "dude", "crazy", "insane", "holy", "damn",
    "dead", "died", "killed", "lmao", "lol", "haha", "hahaha", "scream", "help",
    "noooo", "nooo", "noo", "yooo", "yoo", "whoa", "woah", "oof", "bruhh", "broo",
    "unbelievable", "impossible", "chase", "cops", "police", "explosion", "boom", "crash",
    "no way", "oh my god", "let's go", "lets go", "what the", "clutch", "sheesh", "ayo",
    "ayoo", "chat", "clip", "clipped", "cooked", "fried", "wild", "nah", "nahh", "cap",
    "no shot", "ain't no way", "aint no way", "shut up", "are you kidding", "what is that",
    "hold on", "wait a second", "stop", "run", "headshot", "ace", "victory", "winner",
    "skin", "pulled", "rare", "mythic", "legendary", "scared", "freaking", "actually",
}

CENSOR_WORDS = {
    "fuck", "fucking", "fucked", "fucker", "motherfucker", "shit", "shitty",
    "bitch", "asshole", "dick", "pussy", "cunt", "wtf", "stfu", "bullshit",
}

# Font choices for non-Latin scripts (so captions don't show empty boxes).
NOTO = {
    "te": "Noto Sans Telugu", "hi": "Noto Sans Devanagari", "ta": "Noto Sans Tamil",
    "kn": "Noto Sans Kannada", "ml": "Noto Sans Malayalam", "bn": "Noto Sans Bengali",
}


class ClipperError(Exception):
    """An error with a message that is safe to show to the user."""


# --------------------------------------------------------------------------- helpers
def parse_time(v) -> Optional[float]:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        s = str(v).strip()
        neg = s.startswith("-")
        if neg:
            s = s[1:].strip()
        t = 0.0
        for p in s.split(":"):
            t = t * 60 + float(p)
        return -t if neg else t
    except ValueError:
        raise ClipperError(f"Bad time '{v}'. Use seconds (90), 1:30, 1:02:30, or -10:00 (for live streams)")


def fmt_time(t: float) -> str:
    t = int(round(t))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def run_cmd(cmd: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def need_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ClipperError(
            "ffmpeg is not installed (or not in PATH).\n"
            "  Windows: open Command Prompt and run   winget install Gyan.FFmpeg   then reopen it\n"
            "  Mac:     brew install ffmpeg\n"
            "  Linux:   sudo apt install ffmpeg"
        )


def probe(path: Path) -> Tuple[float, bool]:
    r = run_cmd(["ffprobe", "-v", "error", "-show_entries",
                 "format=duration:stream=codec_type", "-of", "json", str(path)])
    if r.returncode != 0:
        raise ClipperError(f"Could not read the video file: {r.stderr.strip()[-200:]}")
    j = json.loads(r.stdout)
    dur = float(j["format"]["duration"])
    has_audio = any(s.get("codec_type") == "audio" for s in j.get("streams", []))
    return dur, has_audio


def probe_fps(path: Path) -> int:
    """Return 60 for high-FPS (48+ fps) gaming streams, else 30."""
    r = run_cmd([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate", "-of", "default=nw=1:nk=1", str(path),
    ])
    if r.returncode != 0:
        return 30
    raw = (r.stdout or "").strip().splitlines()
    if not raw:
        return 30
    try:
        parts = raw[0].split("/")
        fps = float(parts[0]) / float(parts[1]) if len(parts) == 2 and float(parts[1]) else float(parts[0])
        return 60 if fps >= 48.0 else 30
    except Exception:
        return 30


def censor_word(w: str) -> str:
    """Mask profanity words while keeping leading/trailing punctuation and first letter."""
    m = re.match(r"^([^\w']*)([\w']+)([^\w']*)$", w)
    if not m:
        return w
    pre, core, post = m.groups()
    if core.lower() not in CENSOR_WORDS and re.sub(r"[^\w']", "", w.lower()) not in CENSOR_WORDS:
        return w
    if len(core) <= 2:
        masked = core[0] + "*" * max(1, len(core) - 1)
    elif len(core) == 3:
        masked = core[0] + "*" + core[-1]
    else:
        masked = core[0] + "*" * (len(core) - 1)
    return f"{pre}{masked}{post}"


def auto_hook(words: List[Dict], a: float, b: float, extra: set, fallback: str = "WAIT FOR IT...") -> str:
    """Generate a punchy 3-5 word hook title from the clip's transcript."""
    ws = [w for w in words if a <= w["start"] <= b]
    if not ws:
        return fallback
    vocab = EXCITE_WORDS | extra
    best_win = ws[:min(4, len(ws))]
    best_score = 0.0
    if len(ws) <= 3:
        best_win = ws
    else:
        for size in (3, 4, 5):
            if size > len(ws):
                continue
            for i in range(len(ws) - size + 1):
                win = ws[i:i + size]
                toks = [re.sub(r"[^\w']", "", x["word"].lower()) for x in win]
                txt = " " + " ".join(toks) + " "
                hits = sum(1 for v in vocab if f" {v} " in txt)
                bangs = sum(x["word"].count("!") for x in win)
                stretched = sum(1 for t in toks if re.search(r"(.)\1{2,}", t))
                sc = hits * 2.0 + bangs * 0.5 + stretched * 0.8
                if sc > best_score or (sc > 0 and sc == best_score and len(win) == 4):
                    best_score = sc
                    best_win = win
    raw = " ".join(re.sub(r"[{}\\]", "", x["word"]).strip() for x in best_win)
    raw = re.sub(r"^[^\w'\"]+|[,;:]+$", "", raw).strip()
    if not raw:
        return fallback
    clipped = False
    if len(raw) > 32:
        cut = raw[:32].rsplit(" ", 1)[0].strip()
        raw = cut if len(cut) >= 10 else raw[:32].strip()
        clipped = True
    out = raw.upper()
    if not re.search(r"[.!?]$", out):
        out += "..." if clipped else "!"
    return out


_STORY_FILLERS = {
    "um", "uh", "like", "so", "well", "okay", "ok", "yeah", "bro", "bruh",
    "yo", "literally", "actually", "basically", "wait", "man", "guys",
}
_STORY_KEYWORDS = {
    "new", "skin", "got", "clutch", "win", "won", "died", "killed", "escaped",
    "prison", "trailer", "secret", "boss", "goal", "save", "fail", "caught",
    "banned", "unlock", "unlocked", "found", "insane", "crazy", "reaction",
    "moment", "first", "final", "last", "best", "lights", "minutes", "minute",
}
_KEEP_UPPER = {"GTA", "FPS", "POV", "OMG", "WTF", "VIP", "MVP", "PC", "PS5", "TV", "AI", "IRL"}


def _clean_story_line(txt: str, max_len: int = 38) -> str:
    txt = re.sub(r"[{}\\]", "", txt).strip()
    txt = re.sub(r"\s+", " ", txt).strip(" -|:,;")
    if not txt:
        return ""
    words_out: List[str] = []
    for idx, w in enumerate(txt.split()):
        core = re.sub(r"[^\w']", "", w)
        if core.upper() in _KEEP_UPPER:
            words_out.append(re.sub(r"[A-Za-z0-9]+", lambda m: m.group(0).upper() if m.group(0).upper() in _KEEP_UPPER else m.group(0), w))
        elif idx == 0:
            words_out.append(w[0].upper() + w[1:])
        else:
            words_out.append(w.lower() if w.isupper() and len(w) > 1 else w)
    out = " ".join(words_out)
    if len(out) > max_len:
        cut = out[:max_len].rsplit(" ", 1)[0].strip(" -|:,;")
        out = cut if len(cut) >= 12 else out[:max_len].strip()
    return out


def auto_story_caption(stream_title: str, words: List[Dict], a: float, b: float,
                       extra: set, censor: bool = False) -> str:
    """Detect what the clip is about from speech + title and return one punchy 1-line summary (<= 38 chars)."""
    vocab = EXCITE_WORDS | _STORY_KEYWORDS | (extra or set())
    ws = [w for w in words if a <= w["start"] <= b and w.get("word", "").strip()]

    # Build contiguous spoken phrases split on pauses > 0.7s or sentence boundaries
    phrases: List[List[Dict]] = []
    cur: List[Dict] = []
    for i, w in enumerate(ws):
        cur.append(w)
        gap = (ws[i + 1]["start"] - w["end"]) if i + 1 < len(ws) else 99.0
        if gap > 0.7 or re.search(r"[.?!]$", w["word"].strip()):
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)

    best_phrase = ""
    best_score = 0.0
    for ph in phrases:
        # Strip leading filler tokens
        idx = 0
        while idx < len(ph) and re.sub(r"[^\w']", "", ph[idx]["word"].lower()) in _STORY_FILLERS:
            idx += 1
        trimmed = ph[idx:]
        if len(trimmed) < 3:
            continue
        for size in range(3, min(8, len(trimmed)) + 1):
            for s in range(len(trimmed) - size + 1):
                win = trimmed[s:s + size]
                raw = " ".join(re.sub(r"[{}\\]", "", x["word"]).strip() for x in win)
                raw = re.sub(r"^[^\w'\"]+|[,;:]+$", "", raw).strip()
                if len(raw) < 12 or len(raw) > 42:
                    continue
                toks = [re.sub(r"[^\w']", "", x["word"].lower()) for x in win]
                non_fillers = [t for t in toks if t and t not in _STORY_FILLERS]
                if len(non_fillers) < 2:
                    continue
                kw_hits = sum(1 for t in toks if t in vocab)
                sc = len(non_fillers) * 0.7 + kw_hits * 1.8 - (len(toks) - len(non_fillers)) * 0.6
                if any(x["word"].endswith(("!", "?")) for x in win):
                    sc += 0.5
                if sc > best_score and kw_hits >= 1:
                    best_score = sc
                    best_phrase = raw

    if best_phrase and best_score >= 2.5:
        out = _clean_story_line(best_phrase, max_len=38)
    else:
        # Clean stream title as concise topic fallback
        t = (stream_title or "").strip().replace("_", " ")
        t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t)
        t = re.sub(r"#\S+", " ", t)
        t = re.sub(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", " ", t)
        t = re.sub(r"[^\x00-\x7F]+", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        for sep in (" | ", " - ", " // "):
            if sep in t:
                left = t.split(sep, 1)[0].strip()
                if len(left) >= 8:
                    t = left
                    break
        generic = {"video", "clip", "source", "test", "stream", "live stream", "live_stream", "movie", "recording"}
        if not t or t.lower().replace("_", " ").strip() in generic or len(t) < 4:
            out = "Wait for this insane moment!"
        else:
            react = ""
            for w in ws:
                tok = re.sub(r"[^\w']", "", w["word"].lower())
                if tok in (EXCITE_WORDS | _STORY_KEYWORDS):
                    react = tok
                    break
            topic = _clean_story_line(t, max_len=38)
            if react and len(topic) <= 24 and react.lower() not in topic.lower():
                combo = f"{topic} - {react}!"
                out = combo if len(combo) <= 38 else topic
            else:
                out = topic

    if censor and out:
        out = " ".join(censor_word(w) for w in out.split())
    return out[:38].strip()


def build_youtube_meta(stream_title: str, clip_hook: str, transcript: str,
                       source_time: str = "", rank: int = 1, censor: bool = False,
                       channel: str = "@TexClip", story_text: str = "") -> Dict[str, str]:
    """Generate ready-to-paste YouTube Shorts / Reels Title, Description, and Tags for a clip."""
    clean_title = re.sub(r"\s+", " ", (stream_title or "Stream").strip())
    hook_clean = re.sub(r"\s+", " ", (clip_hook or "WAIT FOR IT...").strip())
    story_clean = re.sub(r"\s+", " ", (story_text or "").strip())
    brand_name = (channel or "@TexClip").strip() or "@TexClip"
    brand_tag = re.sub(r"[^\w]", "", brand_name).lower() or "texclip"
    if censor:
        clean_title = " ".join(censor_word(w) for w in clean_title.split())
        hook_clean = " ".join(censor_word(w) for w in hook_clean.split())
        if story_clean:
            story_clean = " ".join(censor_word(w) for w in story_clean.split())
    lead = story_clean or hook_clean
    base_title = f"{lead} \U0001f525 | {clean_title}"
    if len(base_title) > 88:
        base_title = base_title[:85].rstrip(" -|:") + "..."
    yt_title = f"{base_title} #shorts"

    desc_lines = [
        f"{lead} \U0001f525",
        f"\U0001f514 Follow & subscribe to {brand_name} for daily clips!",
    ]
    words_in_title = [re.sub(r"[^\w]", "", w.lower()) for w in clean_title.split()]
    words_in_title = [w for w in words_in_title if len(w) >= 3 and not w.isdigit()][:6]
    hashtags = [f"#{brand_tag}", "#shorts", "#viral", "#clips", "#gaming", "#highlights"]
    for w in words_in_title[:3]:
        ht = f"#{w}"
        if ht not in hashtags:
            hashtags.append(ht)
    desc_lines.append("\n" + " ".join(hashtags))
    yt_description = "\n".join(desc_lines)

    base_tags = [
        brand_tag, "shorts", "youtube shorts", "viral clips", "stream highlights", "best moments",
        "gaming clips", "streamer reaction", "funny moments", "live stream clips",
    ]
    for w in words_in_title:
        if w not in base_tags:
            base_tags.append(w)
    if len(clean_title) <= 45 and clean_title.lower() not in base_tags:
        base_tags.insert(0, clean_title)
    yt_tags = ", ".join(base_tags)[:450]
    return {"yt_title": yt_title, "yt_description": yt_description, "yt_tags": yt_tags}


def detect_facecam_box(video: Path, start: float, dur: float = 8.0) -> Optional[Dict]:
    """Detect exact streamer facecam rectangle (TL/ML/BL/TR/MR/BR) via temporal edge persistence + skin."""
    sample_dur = min(max(dur, 1.0), 12.0)
    fps = min(1.0, 7.0 / sample_dur)
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", f"{sample_dur:.3f}", "-vf", f"fps={fps:.3f},scale=320:180",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 320 * 180 * 3
    n = len(raw) // frame_sz
    if n == 0:
        return None
    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 180, 320, 3).astype(np.float32)

    # Temporal median gradient keeps static overlay borders sharp while moving gameplay blurs away
    gy = np.median(np.abs(arr[:, 1:, :, :] - arr[:, :-1, :, :]).mean(axis=3), axis=0)  # (179, 320)
    gx = np.median(np.abs(arr[:, :, 1:, :] - arr[:, :, :-1, :]).mean(axis=3), axis=0)  # (180, 319)
    skin = _skin_mask(arr.astype(np.int16)).mean(axis=0).astype(np.float32)            # (180, 320)
    mean_img = arr.mean(axis=0)
    sat_map = (mean_img.max(axis=2) - mean_img.min(axis=2)) / 255.0
    mot_map = np.abs(arr[1:] - arr[:-1]).mean(axis=(0, 3)) / 255.0 if n > 1 else np.zeros((180, 320), dtype=np.float32)

    best = None
    for side in ("left", "right"):
        for cw in range(56, 118, 6):
            for ch in range(34, 78, 6):
                ar = cw / ch
                if ar < 1.15 or ar > 2.05:
                    continue
                xs_list = (0, 4, 8, 14) if side == "left" else (320 - cw, 316 - cw, 312 - cw, 306 - cw)
                for x0 in xs_list:
                    x1 = x0 + cw
                    for y0 in range(0, 180 - ch + 1, 6):
                        y1 = y0 + ch
                        m_top = float(np.percentile(gy[max(0, y0 - 1), x0 + 4:x1 - 4], 40)) if y0 > 2 else -1.0
                        m_bot = float(np.percentile(gy[min(178, y1 - 1), x0 + 4:x1 - 4], 40)) if y1 < 177 else -1.0
                        if m_top < 0:
                            m_top = max(m_bot, 0.0)
                        if m_bot < 0:
                            m_bot = max(m_top, 0.0)
                        ix = min(318, x1 - 1) if side == "left" else max(0, x0 - 1)
                        m_in = float(np.percentile(gx[y0 + 4:y1 - 4, ix], 40))
                        line_score = (min(m_top, m_bot, m_in) * 0.60 + (m_top + m_bot + m_in) / 3.0 * 0.40) / 255.0
                        if line_score < 0.055:
                            continue
                        cx0, cx1 = x0 + cw // 4, x1 - cw // 4
                        cy0, cy1 = y0 + ch // 5, y1 - ch // 5
                        c_sk = float(skin[cy0:cy1, cx0:cx1].mean())
                        sk = float(skin[y0 + 3:y1 - 3, x0 + 3:x1 - 3].mean())
                        if c_sk < 0.045 and sk < 0.035:
                            continue
                        sat = float(sat_map[y0 + 3:y1 - 3, x0 + 3:x1 - 3].mean())
                        mot = float(mot_map[cy0:cy1, cx0:cx1].mean())
                        sc = line_score * 2.2 + min(c_sk, 0.28) * 1.5 + min(sk, 0.22) * 0.8 + min(sat, 0.40) * 0.35 + min(mot, 0.08) * 1.0
                        if best is None or sc > best["score"]:
                            cy_rel = (y0 + ch * 0.5) / 180.0
                            vpos = "t" if cy_rel < 0.34 else ("b" if cy_rel > 0.67 else "m")
                            hpos = "l" if side == "left" else "r"
                            best = {
                                "x": round(x0 / 320.0, 4), "y": round(y0 / 180.0, 4),
                                "w": round(cw / 320.0, 4), "h": round(ch / 180.0, 4),
                                "side": side, "zone": f"{vpos}{hpos}",
                                "score": round(sc, 4), "line": round(line_score, 4),
                                "c_skin": round(c_sk, 4),
                            }
    if best and best["score"] >= 0.34:
        return best
    return None


def detect_facecam_corner(video: Path, start: float, dur: float = 6.0) -> str:
    """Detect which zone (tl/ml/bl/tr/mr/br) holds the streamer's facecam."""
    box = detect_facecam_box(video, start, dur)
    if box is not None:
        return f"split-{box['zone']}"
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", "4", "-vf", "fps=1,scale=320:180",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 320 * 180 * 3
    n = len(raw) // frame_sz
    if n == 0:
        return "split-tl"
    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 180, 320, 3)
    zones = {
        "split-tl": (slice(0, 64), slice(0, 104)),
        "split-ml": (slice(58, 122), slice(0, 104)),
        "split-bl": (slice(116, 180), slice(0, 104)),
        "split-tr": (slice(0, 64), slice(216, 320)),
        "split-mr": (slice(58, 122), slice(216, 320)),
        "split-br": (slice(116, 180), slice(216, 320)),
    }
    best_name, best_score = "split-tl", -1.0
    for name, (ys, xs) in zones.items():
        box_a = arr[:, ys, xs, :].astype(np.int16)
        skin = float(_skin_mask(box_a).mean())
        if skin > best_score:
            best_score, best_name = skin, name
    return best_name


def detect_subject_pan(video: Path, start: float, dur: float) -> str:
    """Compute a smooth horizontal crop center expression [0.15..0.85] tracking the person/motion."""
    fps = min(2.0, 8.0 / max(dur, 1.0))
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", f"{dur:.3f}", "-vf", f"fps={fps:.3f},scale=160:90",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 160 * 90 * 3
    n = len(raw) // frame_sz
    if n < 2:
        return "0.500"
    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 90, 160, 3).astype(np.int16)
    xs = np.linspace(0.0, 1.0, 160)
    centers: List[float] = []
    prev_c = 0.5
    for i in range(n):
        f = arr[i]
        r, g, b = f[..., 0], f[..., 1], f[..., 2]
        skin = ((r > 95) & (g > 40) & (b > 20) & (r > g) & (g > b) & ((r - g) > 15))
        col_w = skin.sum(axis=0).astype(np.float32)
        if col_w.sum() >= 18:
            c = float((col_w * xs).sum() / col_w.sum())
        elif i > 0:
            mot = np.abs(f - arr[i - 1]).mean(axis=(0, 2))
            mot = np.maximum(mot - mot.mean(), 0)
            c = float((mot * xs).sum() / mot.sum()) if mot.sum() > 2.0 else prev_c
        else:
            c = prev_c
        prev_c = min(max(c, 0.15), 0.85)
        centers.append(prev_c)
    x0 = float(np.mean(centers[: max(1, n // 3)]))
    x1 = float(np.mean(centers[max(0, n // 3) : max(1, (2 * n) // 3)]))
    x2 = float(np.mean(centers[max(0, (2 * n) // 3) :]))
    half = max(dur / 2.0, 0.1)
    return (
        f"if(lt(t,{half:.2f}),{x0:.3f}+({x1 - x0:.3f})*t/{half:.2f},"
        f"{x1:.3f}+({x2 - x1:.3f})*min(1,(t-{half:.2f})/{half:.2f}))"
    )


def _skin_mask(box: np.ndarray) -> np.ndarray:
    r, g, b = box[..., 0], box[..., 1], box[..., 2]
    return (r > 95) & (g > 40) & (b > 20) & (r > g) & (g > b) & ((r - g) > 15)


def detect_best_layout(video: Path, start: float, dur: float, bg_video: str = "",
                       cam_box_out: Optional[Dict] = None) -> Tuple[str, str]:
    """Inspect video aspect ratio, exact facecam boxes, and speakers to pick the best 9:16 layout."""
    if (bg_video or "").strip() and _resolve_bg_video(bg_video) is not None:
        return "sludge", "Custom bottom loop video provided"
    pr = run_cmd([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(video),
    ])
    if pr.returncode == 0:
        try:
            st = json.loads(pr.stdout)["streams"][0]
            vw, vh = int(st["width"]), int(st["height"])
            if vh > vw * 1.1:
                return "crop", "Vertical 9:16 video detected"
        except Exception:
            pass

    # 1. Exact facecam rectangle detection (handles TL, ML like IShowSpeed, BL, TR, MR, BR!)
    box = detect_facecam_box(video, start, dur)
    if box is not None:
        if cam_box_out is not None:
            cam_box_out.clear()
            cam_box_out.update(box)
        return "split", f"Streamer facecam ({box['zone'].upper()}) top + gameplay bottom detected"

    sample_dur = min(max(dur, 1.0), 8.0)
    fps = min(1.0, 5.0 / sample_dur)
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", f"{sample_dur:.3f}", "-vf", f"fps={fps:.3f},scale=320:180",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 320 * 180 * 3
    n = len(raw) // frame_sz
    if n == 0:
        return "frame", "Widescreen video detected"
    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 180, 320, 3).astype(np.int16)

    total_skin = float(_skin_mask(arr).mean())
    center_skin = float(_skin_mask(arr[:, 30:150, 95:225, :]).mean())
    left_skin = float(_skin_mask(arr[:, 25:155, 15:140, :]).mean())
    right_skin = float(_skin_mask(arr[:, 25:155, 180:305, :]).mean())
    mid_gap_skin = float(_skin_mask(arr[:, 25:155, 145:175, :]).mean())

    if left_skin >= 0.045 and right_skin >= 0.045 and mid_gap_skin < min(left_skin, right_skin) * 0.85:
        return "podcast", "Two-speaker / podcast layout detected"
    if center_skin >= 0.06 or total_skin >= 0.075:
        return "smart-crop", "Talking / full-cam reaction detected"
    return "frame", "Widescreen gameplay / trailer detected"


def detect_empty_space_y(video: Path, start: float, dur: float, layout: str,
                         has_hook: bool = True, has_subs: bool = True) -> Tuple[int, str]:
    """Find the cleanest empty vertical position (in 1080x1920 pixels) for 1-line story text."""
    if layout in ("blur", "frame"):
        return (555 if has_hook else 520), "above 16:9 video"
    if layout.startswith("split"):
        return 690, "middle seam between streamer & game"
    if layout in ("podcast", "sludge"):
        return 960, "center divider"

    sample_dur = min(max(dur, 1.0), 12.0)
    fps = min(1.0, 3.0 / sample_dur)
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", f"{sample_dur:.3f}",
        "-vf", f"fps={fps:.3f},scale=180:320:force_original_aspect_ratio=increase,crop=180:320",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 180 * 320 * 3
    n = len(raw) // frame_sz
    fallback = (560, "upper-middle empty space") if layout.startswith("pip") else (245, "top empty space")
    if n == 0:
        return fallback

    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 320, 180, 3).astype(np.int16)
    candidates: List[Tuple[int, str, float]] = [
        (560, "upper-middle empty space", 0.02),
        (960, "center empty space", 0.05),
        (1220, "lower-middle empty space", 0.04),
    ]
    if not layout.startswith("pip"):
        candidates.insert(0, (245, "top empty space", 0.0))
    if not has_subs:
        candidates.append((1620, "lower empty space", 0.08))

    best_y, best_label, best_score = fallback[0], fallback[1], 1e9
    for y_px, label, bias in candidates:
        cy = int(round(y_px * 320 / 1920))
        y0, y1 = max(0, cy - 11), min(320, cy + 11)
        band = arr[:, y0:y1, 12:168, :]
        gx = float(np.abs(band[:, :, 1:, :] - band[:, :, :-1, :]).mean() / 255.0)
        gy = float(np.abs(band[:, 1:, :, :] - band[:, :-1, :, :]).mean() / 255.0)
        grad = gx + gy
        std = float(band.std() / 255.0)
        skin = float(_skin_mask(band).mean())
        busyness = grad * 1.6 + std * 0.6 + skin * 3.5 + bias
        if busyness < best_score:
            best_score = busyness
            best_y, best_label = y_px, label
    return best_y, best_label


def detect_active_speaker_segments(video: Path, start: float, dur: float) -> Tuple[str, str]:
    """Detect left vs right active speaker intervals via 2 fps motion sampling for podcast split."""
    if dur < 1.5:
        return "", ""
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", f"{dur:.3f}",
        "-vf", "fps=2,scale=160:90", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    frame_sz = 160 * 90 * 3
    n = len(raw) // frame_sz
    if n < 4:
        return "", ""
    arr = np.frombuffer(raw[: n * frame_sz], dtype=np.uint8).reshape(n, 90, 160, 3).astype(np.int16)
    ml = np.abs(arr[1:, :, 10:78, :] - arr[:-1, :, 10:78, :]).mean(axis=(1, 2, 3))
    mr = np.abs(arr[1:, :, 82:150, :] - arr[:-1, :, 82:150, :]).mean(axis=(1, 2, 3))
    if float(max(ml.max(), mr.max())) < 0.8:
        return "", ""

    labels: List[str] = []
    prev = "L" if float(ml.sum()) >= float(mr.sum()) else "R"
    for i in range(len(ml)):
        s0, s1 = max(0, i - 1), min(len(ml), i + 2)
        sml = float(ml[s0:s1].mean())
        smr = float(mr[s0:s1].mean())
        if sml > smr * 1.15 and sml > 0.6:
            prev = "L"
        elif smr > sml * 1.15 and smr > 0.6:
            prev = "R"
        labels.append(prev)

    l_spans: List[Tuple[float, float]] = []
    r_spans: List[Tuple[float, float]] = []
    cur_side = labels[0]
    seg_start = 0.0
    for i, side in enumerate(labels):
        t_end = min(dur, (i + 1) * 0.5)
        if side != cur_side:
            (l_spans if cur_side == "L" else r_spans).append((seg_start, i * 0.5))
            cur_side = side
            seg_start = i * 0.5
        if i == len(labels) - 1:
            (l_spans if cur_side == "L" else r_spans).append((seg_start, max(t_end, dur)))

    def _to_expr(spans: List[Tuple[float, float]]) -> str:
        valid = [(a0, b0) for a0, b0 in spans if b0 - a0 >= 0.4][:20]
        return "+".join(f"between(t,{a0:.2f},{b0:.2f})" for a0, b0 in valid)

    return _to_expr(l_spans), _to_expr(r_spans)


def _ensure_reaction_stickers() -> Dict[str, Path]:
    """Create crisp circular RGBA reaction emoji stickers in branding/reactions/ if missing."""
    specs = {
        "fire": ("\U0001f525", "FIRE"),
        "shock": ("\U0001f631", "OMG"),
        "skull": ("\U0001f480", "RIP"),
        "laugh": ("\U0001f602", "LOL"),
    }
    REACT_DIR.mkdir(parents=True, exist_ok=True)
    out: Dict[str, Path] = {}
    missing = [k for k in specs if not (REACT_DIR / f"{k}.png").is_file()]
    if missing:
        try:
            from PIL import Image, ImageDraw, ImageFont

            emoji_font = None
            em_path = Path(r"C:\Windows\Fonts\seguiemj.ttf")
            if em_path.is_file():
                try:
                    emoji_font = ImageFont.truetype(str(em_path), 109)
                except Exception:
                    emoji_font = None
            txt_font = None
            for fp in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\impact.ttf"):
                if Path(fp).is_file():
                    try:
                        txt_font = ImageFont.truetype(fp, 38)
                        break
                    except Exception:
                        pass

            for k in missing:
                ch, label = specs[k]
                p = REACT_DIR / f"{k}.png"
                im = Image.new("RGBA", (140, 140), (0, 0, 0, 0))
                d = ImageDraw.Draw(im)
                d.ellipse((4, 4, 135, 135), fill=(14, 17, 24, 215), outline=(255, 210, 63, 240), width=4)
                rendered = False
                if emoji_font is not None:
                    try:
                        d.text((70, 72), ch, font=emoji_font, anchor="mm", embedded_color=True)
                        arr = np.array(im)
                        if int((arr[:, :, 3] > 20).sum()) > 100:
                            rendered = True
                    except Exception:
                        rendered = False
                if not rendered:
                    fnt = txt_font or ImageFont.load_default()
                    d.text((70, 70), label, font=fnt, fill=(255, 210, 63, 255), anchor="mm")
                im.save(p, "PNG")
        except Exception:
            pass
    for k in specs:
        p = REACT_DIR / f"{k}.png"
        if p.is_file():
            out[k] = p
    return out


def _pick_reaction_emoji(words: List[Dict], a: float, b: float, story_text: str = "") -> Optional[Path]:
    """Choose the best matching reaction sticker for a clip's words/story."""
    stickers = _ensure_reaction_stickers()
    if not stickers:
        return None
    toks = [
        re.sub(r"[^\w']", "", w["word"].lower())
        for w in words
        if a <= w.get("start", 0.0) <= b
    ]
    toks.extend(re.sub(r"[^\w']", "", t.lower()) for t in (story_text or "").split())
    tset = set(toks)
    if tset & {"lol", "lmao", "haha", "hahaha", "funny", "laugh", "laughing"}:
        return stickers.get("laugh") or stickers.get("fire")
    if tset & {"dead", "died", "killed", "rip", "fail", "oof", "wasted"}:
        return stickers.get("skull") or stickers.get("fire")
    if tset & {"wtf", "omg", "crazy", "insane", "unbelievable", "impossible", "whoa", "woah", "caught", "banned", "skin"}:
        return stickers.get("shock") or stickers.get("fire")
    return stickers.get("fire")


def _resolve_bgm(bgm: str) -> Tuple[str, Optional[Path]]:
    """Resolve BGM mode: ('none', None), ('auto', None), or ('file', Path)."""
    b = (bgm or "").strip()
    if not b or b.lower() == "none":
        return "none", None
    if b.lower() == "auto":
        return "auto", None
    p = Path(b.strip('"'))
    if p.is_file():
        return "file", p
    p2 = BGM_DIR / p.name
    if p2.is_file():
        return "file", p2
    return "none", None


def _make_thumbnail(clip_mp4: Path, peak: float, dur: float, out_jpg: Path) -> Optional[str]:
    """Capture a crisp enhanced keyframe thumbnail near the clip's climax."""
    try:
        ts = min(max(float(peak), 0.5), max(float(dur) - 0.5, 0.0))
        r = run_cmd([
            "ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{ts:.3f}",
            "-i", str(clip_mp4), "-frames:v", "1",
            "-vf", "unsharp=5:5:0.7:5:5:0.0,eq=contrast=1.06:saturation=1.10",
            "-q:v", "2", str(out_jpg),
        ])
        if r.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 0:
            return out_jpg.name
    except Exception:
        pass
    return None


def _best_video_encoder() -> List[str]:
    """Pick the fastest available H.264 hardware encoder with speed-tuned quality presets."""
    global _ENC
    if _ENC is not None:
        return list(_ENC)
    candidates = [
        ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20"],
        ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "20"],
        ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20"],
    ]
    for enc in candidates:
        r = run_cmd([
            "ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi",
            "-i", "nullsrc=s=1080x1920:d=0.2:r=30", *enc,
            "-pix_fmt", "yuv420p", "-f", "mp4", "-y", os.devnull,
        ])
        if r.returncode == 0:
            _ENC = enc
            return list(_ENC)
    _ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    return list(_ENC)


# --------------------------------------------------------------------------- 1. download
class _KeepAliveFetcher:
    """Thread-local persistent HTTPS keep-alive pool for blazing-fast DASH segment downloads."""

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self._local = threading.local()
        self._ctx = ssl.create_default_context()
        self._conns: List[http.client.HTTPConnection] = []
        self._lock = threading.Lock()

    def _get_conn(self, scheme: str, host: str, port: Optional[int]) -> http.client.HTTPConnection:
        key = (scheme, host, port)
        conns = getattr(self._local, "conns", None)
        if conns is None:
            conns = {}
            self._local.conns = conns
        conn = conns.get(key)
        if conn is None:
            if scheme == "https":
                conn = http.client.HTTPSConnection(host, port or 443, timeout=self.timeout, context=self._ctx)
            else:
                conn = http.client.HTTPConnection(host, port or 80, timeout=self.timeout)
            conns[key] = conn
            with self._lock:
                self._conns.append(conn)
        return conn

    def _drop_conn(self, scheme: str, host: str, port: Optional[int]):
        conns = getattr(self._local, "conns", None)
        if conns and (scheme, host, port) in conns:
            try:
                conns.pop((scheme, host, port)).close()
            except Exception:
                pass

    def fetch(self, seg_url: str, retries: int = 4) -> bytes:
        u = urlsplit(seg_url)
        target = u.path + (f"?{u.query}" if u.query else "")
        last_err: Optional[Exception] = None
        for attempt in range(retries):
            try:
                conn = self._get_conn(u.scheme, u.hostname or "", u.port)
                conn.request("GET", target, headers={"Connection": "keep-alive", "User-Agent": "Mozilla/5.0"})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status == 200:
                    return data
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    with urllib.request.urlopen(resp.getheader("Location"), timeout=self.timeout) as r2:
                        return r2.read()
                if resp.status in (404, 410):
                    raise urllib.error.HTTPError(seg_url, resp.status, "Not Found", resp.headers, None)
                last_err = RuntimeError(f"HTTP {resp.status}")
                self._drop_conn(u.scheme, u.hostname or "", u.port)
                if resp.status in (401, 403, 429, 500, 502, 503):
                    time.sleep(0.25 * (attempt + 1))
            except urllib.error.HTTPError:
                raise
            except Exception as e:
                last_err = e
                self._drop_conn(u.scheme, u.hostname or "", u.port)
                time.sleep(0.15 * (attempt + 1))
        raise last_err if last_err else RuntimeError("Segment fetch failed")

    def close(self):
        with self._lock:
            for c in self._conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._conns.clear()


def _resolve_live_range(start: Optional[float], end: Optional[float], head_sq: int,
                        target_dur: float, default_window: float = 3600.0) -> Tuple[float, float, int, int, float, float]:
    """Map user Start/End times (or default live lookback window) onto live DASH segment indices."""
    if head_sq < 2:
        raise ClipperError("This live stream does not have enough live buffer yet. Try again in a moment.")
    td = max(float(target_dur or 5.0), 1.0)
    live_now_s = head_sq * td
    safe_live_edge = max(0.0, live_now_s - td)
    win_s = min(max(float(default_window or 3600.0), 60.0), 7200.0)

    has_neg = (start is not None and start < 0) or (end is not None and end < 0)
    has_pos = (start is not None and start > 0) or (end is not None and end > 0)
    if has_neg and has_pos:
        raise ClipperError(
            "Don't mix negative and positive times. Use either 0:10:00 to 0:15:00 (from start) "
            "OR -1:00:00 to 0 (before live)."
        )

    if start is None and end is None:
        req_end_s = safe_live_edge
        req_start_s = max(0.0, req_end_s - win_s)
    elif has_neg:
        if start is not None:
            req_start_s = max(0.0, live_now_s + start)
            if end is None:
                req_end_s = min(safe_live_edge, req_start_s + 7200.0)
            else:
                req_end_s = min(safe_live_edge, max(0.0, live_now_s + end))
        else:
            req_end_s = min(safe_live_edge, max(0.0, live_now_s + float(end)))
            req_start_s = max(0.0, req_end_s - win_s)
    else:
        req_start_s = max(0.0, start or 0.0)
        if end is None:
            req_end_s = min(safe_live_edge, req_start_s + min(win_s, 3600.0))
        else:
            req_end_s = min(safe_live_edge, end)

    if req_end_s <= req_start_s + 2.0:
        raise ClipperError(
            f"That live time range is empty or hasn't happened yet "
            f"(live stream is currently around {fmt_time(live_now_s)})."
        )
    span = req_end_s - req_start_s
    if span > 7200.0:
        raise ClipperError("For live streams, please select a time range of 2 hours or less at a time.")

    start_sq = max(0, int(req_start_s // td))
    end_sq = min(head_sq, max(start_sq + 1, int(math.ceil(req_end_s / td))))
    trim_start = max(0.0, req_start_s - start_sq * td)
    return req_start_s, req_end_s, start_sq, end_sq, trim_start, span


def _fetch_segment(seg_url: str, retries: int = 2) -> bytes:
    last_err: Optional[Exception] = None
    for _ in range(retries):
        try:
            with urllib.request.urlopen(seg_url, timeout=15) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
    raise last_err if last_err else RuntimeError("Segment fetch failed")


def _select_live_dash_formats(fmts: List[Dict], max_height: int) -> Tuple[Optional[Dict], Optional[Dict]]:
    v_cands = [
        f for f in fmts
        if f.get("url") and f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= max_height
    ]
    v_cands.sort(
        key=lambda f: (
            int(f.get("height") or 0),
            1 if (f.get("ext") == "mp4" or "avc" in str(f.get("vcodec", ""))) else 0,
            float(f.get("fps") or 0),
            float(f.get("tbr") or 0),
        ),
        reverse=True,
    )
    a_cands = [
        f for f in fmts
        if f.get("url") and f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    a_cands.sort(
        key=lambda f: (
            1 if str(f.get("format_id")) == "140" else 0,
            1 if (f.get("ext") == "m4a" or "mp4a" in str(f.get("acodec", ""))) else 0,
            float(f.get("abr") or f.get("tbr") or 0),
        ),
        reverse=True,
    )
    return (v_cands[0] if v_cands else None), (a_cands[0] if a_cands else None)


def _open_live_dash_session(url: str, max_height: int, cookies_file: Path,
                            cookies_browser: Optional[str]) -> Optional[Dict]:
    """Extract YouTube live_from_start DASH formats + current head sequence number."""
    import yt_dlp

    ydl_opts: Dict = {"quiet": True, "no_warnings": True, "live_from_start": True, "js_runtimes": {"node": {}}}
    if cookies_file.is_file():
        ydl_opts["cookiefile"] = str(cookies_file)
    elif cookies_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_browser,)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        linfo = ydl.extract_info(url, download=False)
    fmts = (linfo or {}).get("formats") or []
    vfmt, afmt = _select_live_dash_formats(fmts, max_height)
    if not vfmt or not afmt:
        return None
    req = urllib.request.Request(vfmt["url"], method="HEAD")
    with urllib.request.urlopen(req, timeout=15) as resp:
        head_sq = int(resp.headers["X-Head-Seqnum"])
    td = float(vfmt.get("target_duration") or 5.0)
    return {
        "vfmt": vfmt, "afmt": afmt, "head_sq": head_sq, "td": td,
        "title": (linfo or {}).get("title") or "live_stream",
        "channel": (linfo or {}).get("channel") or (linfo or {}).get("uploader") or "",
    }


def _download_dash_segments(vfmt: Optional[Dict], afmt: Dict, start_sq: int, end_sq: int,
                            work_dir: Path, stem: str, audio_only: bool = False,
                            progress: Callable[[float], None] = lambda p: None) -> Path:
    """Download DASH segment range [start_sq, end_sq) concurrently with HTTP keep-alive."""
    sqs = list(range(start_sq, end_sq))
    if not sqs:
        raise ClipperError("No live segments in requested range.")
    fetcher = _KeepAliveFetcher(timeout=15)
    a_map: Dict[int, bytes] = {}
    v_map: Dict[int, bytes] = {}
    total = len(sqs)
    done = 0
    failed = 0

    def _grab_one(sq: int) -> Tuple[int, Optional[bytes], Optional[bytes]]:
        ab = fetcher.fetch(f"{afmt['url']}&sq={sq}")
        vb = fetcher.fetch(f"{vfmt['url']}&sq={sq}") if (not audio_only and vfmt is not None) else None
        if audio_only and total > 80:
            time.sleep(0.025)
        return sq, vb, ab

    try:
        workers = 5 if audio_only else 6
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_grab_one, sq) for sq in sqs]
            for fut in futs:
                try:
                    sq, vb, ab = fut.result()
                    if ab:
                        a_map[sq] = ab
                    if vb:
                        v_map[sq] = vb
                except Exception:
                    failed += 1
                done += 1
                if done == total or done % max(1, total // 40) == 0:
                    progress(100.0 * done / total)
    finally:
        fetcher.close()

    if not a_map or (not audio_only and not v_map) or (failed > total * 0.25):
        raise ClipperError("Could not download enough live segments from that time window.")

    if audio_only:
        out_a = work_dir / f"{stem}_audio.m4a"
        with open(out_a, "wb") as af:
            for sq in sqs:
                if sq in a_map:
                    af.write(a_map[sq])
        return out_a

    v_tmp = work_dir / f"_{stem}_v.mp4"
    a_tmp = work_dir / f"_{stem}_a.m4a"
    with open(v_tmp, "wb") as vf, open(a_tmp, "wb") as af:
        for sq in sqs:
            if sq in v_map and sq in a_map:
                vf.write(v_map[sq])
                af.write(a_map[sq])
    out_mp4 = work_dir / f"{stem}.mp4"
    mux = run_cmd([
        "ffmpeg", "-y", "-v", "error", "-nostdin",
        "-i", str(v_tmp), "-i", str(a_tmp),
        "-c", "copy", "-movflags", "+faststart", str(out_mp4),
    ])
    if mux.returncode != 0 or not out_mp4.is_file():
        out_mp4 = work_dir / f"{stem}.mkv"
        mux = run_cmd([
            "ffmpeg", "-y", "-v", "error", "-nostdin",
            "-i", str(v_tmp), "-i", str(a_tmp), "-c", "copy", str(out_mp4),
        ])
    for tmp in (v_tmp, a_tmp):
        if tmp.is_file():
            tmp.unlink()
    if mux.returncode != 0 or not out_mp4.is_file():
        raise ClipperError("Could not mux live video segments: " + mux.stderr.strip()[-200:])
    return out_mp4


def probe_source_info(source: str, cookies_browser: Optional[str] = None) -> Dict:
    """Quickly inspect a YouTube / Twitch / local video to detect LIVE status, title, channel, and duration."""
    src = (source or "").strip().strip('"')
    if not src:
        raise ClipperError("Empty link or file path.")
    local = Path(src)
    if not re.match(r"https?://", src) and local.exists():
        dur, _ = probe(local)
        return {
            "source": src, "title": local.stem, "channel": "Local Video",
            "thumbnail": "", "is_live": False, "live_status": "local",
            "duration": round(dur, 1), "elapsed_live_s": None,
        }
    if importlib.util.find_spec("yt_dlp") is None:
        raise ClipperError("yt-dlp is not installed.")
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--js-runtimes", "node"]
    cookies_file = Path(__file__).resolve().parent / "cookies.txt"
    if cookies_file.is_file():
        base += ["--cookies", str(cookies_file)]
    elif cookies_browser:
        base += ["--cookies-from-browser", cookies_browser]
    r = run_cmd(base + ["--dump-single-json", src])
    if r.returncode != 0:
        raise ClipperError("Could not inspect link: " + "\n".join(r.stderr.strip().splitlines()[-2:]))
    info = json.loads(r.stdout)
    is_live = bool(info.get("is_live") or info.get("live_status") == "is_live")
    elapsed_live_s = None
    if is_live:
        try:
            sess = _open_live_dash_session(src, 1080, cookies_file, cookies_browser)
            if sess:
                elapsed_live_s = round(sess["head_sq"] * sess["td"], 1)
        except Exception:
            pass
    return {
        "source": src,
        "title": info.get("title") or "Untitled Stream",
        "channel": info.get("channel") or info.get("uploader") or "",
        "thumbnail": info.get("thumbnail") or "",
        "is_live": is_live,
        "live_status": info.get("live_status") or ("is_live" if is_live else "vod"),
        "duration": info.get("duration"),
        "elapsed_live_s": elapsed_live_s,
    }


def _download_live_stream(url: str, info: Dict, work_dir: Path, max_height: int,
                          start: Optional[float], end: Optional[float],
                          cookies_file: Path, cookies_browser: Optional[str],
                          base: List[str], log, progress,
                          live_meta: Optional[Dict] = None,
                          source_stem: str = "source",
                          live_window: float = 3600.0,
                          fast_live_audio: bool = False) -> Tuple[Path, str]:
    """Download a bounded timeline slice from an active LIVE stream (Keep-Alive DASH primary, HLS DVR fallback)."""
    title = info.get("title") or "live_stream"
    channel = info.get("channel") or info.get("uploader") or ""
    log(f"LIVE stream detected: {title}")
    for old in work_dir.glob(f"{source_stem}.*"):
        old.unlink()

    # Tier 1: YouTube DASH live_from_start direct segment download with keep-alive pool
    tier1_err = ""
    try:
        sess = _open_live_dash_session(url, max_height, cookies_file, cookies_browser)
        if sess:
            vfmt, afmt, head_sq, td = sess["vfmt"], sess["afmt"], sess["head_sq"], sess["td"]
            req_s, req_e, start_sq, end_sq, trim_start, span = _resolve_live_range(
                start, end, head_sq, td, default_window=live_window
            )
            # Verify start_sq is still inside YouTube's retention buffer; if expired, clamp forward cleanly
            try:
                _fetch_segment(f"{afmt['url']}&sq={start_sq}")
            except urllib.error.HTTPError:
                # Stream may have been live > retention limit; try moving start_sq closer to live edge if positive
                if start is None and end is None:
                    start_sq = max(start_sq, head_sq - int(min(1800.0, span) // td))
                    req_s = start_sq * td
                    span = max(td * 2, req_e - req_s)
                    trim_start = 0.0
                    _fetch_segment(f"{afmt['url']}&sq={start_sq}")
                else:
                    raise

            # Fast 2-stage live scan for long windows (> 4 min): audio-only scan first, 1080p video only for winners!
            if fast_live_audio and span > 240.0 and live_meta is not None:
                log(
                    f"Fast 1-hr LIVE audio scan: {fmt_time(req_s)} to {fmt_time(req_e)} "
                    f"({int(round(span / 60))} min, {end_sq - start_sq} audio chunks)..."
                )
                out_audio = _download_dash_segments(
                    None, afmt, start_sq, end_sq, work_dir, source_stem, audio_only=True, progress=progress
                )
                live_meta.update({
                    "is_live": True,
                    "audio_only_scan": True,
                    "dash_sess": sess,
                    "start_sq": start_sq,
                    "end_sq": end_sq,
                    "td": td,
                    "a0": trim_start,
                    "span": span,
                    "dl_offset": start_sq * td,
                    "channel": sess.get("channel") or channel,
                })
                progress(100)
                return out_audio, title

            log(
                f"Downloading LIVE timeline {fmt_time(req_s)} to {fmt_time(req_e)} "
                f"({int(round(span))}s @ {vfmt.get('height')}p)..."
            )
            out_mp4 = _download_dash_segments(
                vfmt, afmt, start_sq, end_sq, work_dir, source_stem, audio_only=False, progress=progress
            )
            if live_meta is not None:
                live_meta.update({
                    "is_live": True,
                    "audio_only_scan": False,
                    "a0": trim_start,
                    "span": span,
                    "dl_offset": start_sq * td,
                    "channel": sess.get("channel") or channel,
                })
            progress(100)
            return out_mp4, title
    except ClipperError:
        raise
    except Exception as e:
        tier1_err = str(e)

    # Tier 2: HLS DVR fallback via yt-dlp --download-sections (no --live-from-start)
    if (start is not None and start < 0) or (end is not None and end < 0):
        raise ClipperError(
            "Could not fetch that negative live offset from YouTube DASH.\n"
            "Try entering a positive Start/End time (e.g. 0:00:00 to 0:05:00) "
            "or leave Start/End blank to grab from the live DVR window."
        )
    s = max(0.0, start or 0.0)
    e = end if (end is not None and end > s) else s + min(float(live_window or 300.0), 900.0)
    if e - s > 7200.0:
        raise ClipperError("For live streams, please select a time range of 2 hours or less at a time.")
    log(f"Downloading LIVE stream DVR range {fmt_time(s)} to {fmt_time(e)}...")
    fmt = f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b"
    cmd = base + [
        "-f", fmt, "--download-sections", f"*{s}-{e}", "--force-keyframes-at-cuts",
        "--merge-output-format", "mp4", "--newline",
        "-o", str(work_dir / f"{source_stem}.%(ext)s"),
    ]
    p = subprocess.Popen(cmd + [url], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail: List[str] = []
    for line in p.stdout:  # type: ignore[union-attr]
        tail = (tail + [line.strip()])[-6:]
        m = re.search(r"\[download\]\s+([\d.]+)%", line)
        if m:
            progress(float(m.group(1)))
    p.wait()
    files = [f for f in work_dir.glob(f"{source_stem}.*") if f.suffix not in (".part", ".ytdl")]
    if p.returncode == 0 and files:
        if live_meta is not None:
            live_meta.update({"is_live": True, "audio_only_scan": False, "a0": 0.0, "span": None, "dl_offset": s, "channel": channel})
        progress(100)
        return files[0], title
    detail = tier1_err or "\n".join(tail[-3:])
    raise ClipperError(
        "Could not download that live stream timeline. This live stream may have Live Rewind (DVR) "
        f"disabled, or that time is outside its live buffer.\n{detail}"
    )


def download_video(url, work_dir: Path, max_height, start, end, cookies_browser, log, progress,
                   use_cache: bool = True, live_meta: Optional[Dict] = None,
                   source_stem: str = "source", live_window: float = 3600.0,
                   fast_live_audio: bool = False) -> Tuple[Path, str]:
    cache_dir = work_dir.parent / "_cache"
    key = hashlib.sha1(f"{url}|{max_height}|{start or ''}|{end or ''}".encode()).hexdigest()[:16]
    cached_mp4 = cache_dir / f"{key}.mp4"
    cached_meta = cache_dir / f"{key}.json"
    if use_cache and cached_mp4.is_file() and cached_meta.is_file():
        try:
            meta_j = json.loads(cached_meta.read_text(encoding="utf-8"))
            title = meta_j.get("title") or "video"
            if live_meta is not None and meta_j.get("channel"):
                live_meta["channel"] = meta_j["channel"]
            log(f"Using cached download: {title}")
            progress(100)
            return cached_mp4, title
        except Exception:
            pass

    if importlib.util.find_spec("yt_dlp") is None:
        raise ClipperError("yt-dlp is not installed. Run:   pip install yt-dlp")
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--js-runtimes", "node"]
    cookies_file = Path(__file__).resolve().parent / "cookies.txt"
    if cookies_file.is_file():
        base += ["--cookies", str(cookies_file)]
    elif cookies_browser:
        base += ["--cookies-from-browser", cookies_browser]

    log("Reading video info...")
    r = run_cmd(base + ["--dump-single-json", url])
    if r.returncode != 0 and "Sign in to confirm" in r.stderr and not cookies_file.is_file() and not cookies_browser:
        for br in ("firefox", "edge", "chrome"):
            r2 = run_cmd(base + ["--cookies-from-browser", br, "--dump-single-json", url])
            if r2.returncode == 0:
                base += ["--cookies-from-browser", br]
                r = r2
                break
    if r.returncode != 0:
        err = r.stderr.strip()
        if "Sign in to confirm" in err or "cookie database" in err:
            raise ClipperError(
                "YouTube blocked this video because it is 18+ age-restricted (or requires sign-in).\n"
                "To clip age-restricted YouTube videos on Windows:\n"
                "  1. Export your YouTube cookies as 'cookies.txt' (using the 'Get cookies.txt LOCALLY' browser extension) "
                f"and save it in: {cookies_file.parent}\n"
                "  2. Or use a non-age-restricted YouTube link or a downloaded .mp4 file."
            )
        raise ClipperError("Could not open that link:\n" + "\n".join(err.splitlines()[-3:]))
    info = json.loads(r.stdout)
    is_live = bool(info.get("is_live") or info.get("live_status") == "is_live")
    if is_live:
        return _download_live_stream(
            url, info, work_dir, max_height, start, end, cookies_file, cookies_browser,
            base, log, progress, live_meta=live_meta, source_stem=source_stem,
            live_window=live_window, fast_live_audio=fast_live_audio,
        )
    if (start is not None and start < 0) or (end is not None and end < 0):
        raise ClipperError(
            "Negative times like -10:00 are only for YouTube Live streams. "
            "Use normal times like 0:10:00 for recorded videos."
        )
    title = info.get("title") or "video"
    channel = info.get("channel") or info.get("uploader") or ""
    if live_meta is not None:
        live_meta["channel"] = channel
    log(f"Found: {title}")

    for old in work_dir.glob(f"{source_stem}.*"):
        old.unlink()
    fmt = f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b"
    cmd = base + ["-f", fmt, "--merge-output-format", "mp4", "--newline",
                  "-o", str(work_dir / f"{source_stem}.%(ext)s")]
    if start or end:
        s = start or 0
        e = "inf" if not end else end
        cmd += ["--download-sections", f"*{s}-{e}", "--force-keyframes-at-cuts"]
    log("Downloading (long streams are big - use Start/End to grab only part)...")
    p = subprocess.Popen(cmd + [url], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail: List[str] = []
    for line in p.stdout:  # type: ignore[union-attr]
        tail = (tail + [line.strip()])[-6:]
        m = re.search(r"\[download\]\s+([\d.]+)%", line)
        if m:
            progress(float(m.group(1)))
    p.wait()
    files = [f for f in work_dir.glob(f"{source_stem}.*") if f.suffix not in (".part", ".ytdl")]
    if p.returncode != 0 or not files:
        raise ClipperError("Download failed:\n" + "\n".join(tail[-3:]))
    if use_cache:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(files[0], cached_mp4)
            cached_meta.write_text(json.dumps({"title": title, "url": url, "channel": channel}), encoding="utf-8")
        except Exception:
            pass
    return files[0], title


# --------------------------------------------------------------------------- 2. multi-signal hype & loudness
def _robust_z(arr: np.ndarray) -> np.ndarray:
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med))) * 1.4826
    return (arr - med) / max(mad, 1e-3)


def viral_audio_features(path: Path, start: float, dur: Optional[float]) -> Tuple[np.ndarray, np.ndarray]:
    """Compute multi-signal hype score (loudness + sudden jump + vocal/scream FFT energy) and raw loudness z."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path)]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frame_samples = int(SR * FRAME_SEC)
    frame_bytes = frame_samples * 2
    # FFT frequency bins for 16 kHz / 8000 samples (2 Hz per bin)
    freqs = np.fft.rfftfreq(frame_samples, d=1.0 / SR)
    vocal_mask = (freqs >= 400.0) & (freqs <= 3500.0)
    rumble_mask = (freqs >= 20.0) & (freqs < 250.0)

    rms_list: List[float] = []
    vocal_list: List[float] = []
    buf = b""
    while True:
        chunk = p.stdout.read(frame_bytes * 120)  # type: ignore[union-attr]
        if not chunk:
            break
        buf += chunk
        n = len(buf) // frame_bytes
        if n:
            a = np.frombuffer(buf[: n * frame_bytes], dtype=np.int16).astype(np.float32) / 32768.0
            mat = a.reshape(n, frame_samples)
            rms_list.extend(np.sqrt((mat ** 2).mean(axis=1)).tolist())
            spec = np.abs(np.fft.rfft(mat, axis=1)) ** 2
            v_e = spec[:, vocal_mask].mean(axis=1)
            r_e = spec[:, rumble_mask].mean(axis=1)
            vocal_list.extend(np.log10((v_e + 1e-6) / (r_e + 1e-5)).tolist())
            buf = buf[n * frame_bytes:]
    p.wait()
    if len(rms_list) < 4:
        raise ClipperError("Could not read any audio from this video.")

    db = 20.0 * np.log10(np.asarray(rms_list, dtype=np.float32) + 1e-5)
    z_db = _robust_z(db)

    # Sudden jump: rise above trailing 4-second (8-frame) baseline (catches screams, laughs, shock!)
    jump = np.zeros_like(db)
    for i in range(len(db)):
        s0 = max(0, i - 8)
        base = float(np.median(db[s0:i])) if i > 0 else float(db[0])
        jump[i] = max(0.0, float(db[i]) - base)
    z_jump = _robust_z(jump)

    vocal_arr = np.asarray(vocal_list, dtype=np.float32)
    z_vocal = _robust_z(vocal_arr)

    # Weight loudness + sudden hype spike + vocal excitement (penalizes steady monotone engine noise)
    hype = 0.45 * np.clip(z_db, -3, 8) + 0.30 * np.clip(z_jump, -2, 8) + 0.25 * np.clip(z_vocal, -2, 6)
    return hype, z_db


def loudness_z(path: Path, start: float, dur: Optional[float]) -> np.ndarray:
    """Backwards-compatible wrapper returning multi-signal hype curve per 0.5 s frame."""
    hype, _ = viral_audio_features(path, start, dur)
    return hype


def visual_action_score(video: Path, a: float, b: float) -> float:
    """Measure visual excitement (camera motion + scene cuts) on [a, b] -> bonus in [0.0..1.2]."""
    dur = max(1.0, b - a)
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{a:.3f}",
        "-i", str(video), "-t", f"{min(dur, 40.0):.3f}",
        "-vf", "fps=1,scale=96:54", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    fsz = 96 * 54 * 3
    n = len(raw) // fsz
    if n < 3:
        return 0.0
    arr = np.frombuffer(raw[: n * fsz], dtype=np.uint8).reshape(n, 54, 96, 3).astype(np.float32)
    diffs = np.abs(arr[1:] - arr[:-1]).mean(axis=(1, 2, 3)) / 255.0
    peak_mot = float(np.percentile(diffs, 85))
    mean_mot = float(diffs.mean())
    return round(min(1.2, peak_mot * 2.4 + mean_mot * 1.4), 3)


def pick_windows(z: np.ndarray, length: float, n: int, stride=4.0, min_gap=10.0, peak_pos=0.35):
    """Best non-overlapping windows shifted so the climax lands ~35% in, spread across the video."""
    fps = 1.0 / FRAME_SEC
    W = max(2, int(length * fps))
    total = len(z)
    if total <= W:
        return [(0.0, total * FRAME_SEC, float(max(np.clip(z, -3, 8).mean(), 0)))]
    zc = np.clip(z, -3, 8)
    k = max(1, int(W * 0.18))
    step = max(1, int(stride * fps))
    scored = []
    for s in range(0, total - W + 1, step):
        w = zc[s:s + W]
        top = float(np.partition(w, -k)[-k:].mean())
        mx = float(w.max())
        mn = float(w.mean())
        contrast = max(0.0, mx - mn)
        scored.append((0.45 * top + 0.25 * mx + 0.15 * mn + 0.15 * contrast, s))
    scored.sort(reverse=True)
    total_sec = total * FRAME_SEC
    # Spread moments across longer videos so we don't grab 3 clips from the same 90 seconds
    adaptive_gap = max(float(min_gap), min(90.0, (total_sec - n * length) / max(n * 2.2, 4.0)))
    chosen: List[Tuple[float, float, float]] = []
    for gap in (adaptive_gap, float(min_gap), 2.0):
        for sc, s in scored:
            if len(chosen) >= n:
                break
            peak = s + int(np.argmax(z[s:s + W]))
            s2 = min(max(int(round(peak - peak_pos * W)), 0), total - W)
            a, b = s2 * FRAME_SEC, (s2 + W) * FRAME_SEC
            if any(a < cb + gap and ca < b + gap for ca, cb, _ in chosen):
                continue
            chosen.append((a, b, float(max(sc, 0.0))))
        if len(chosen) >= n:
            break
    return chosen


# --------------------------------------------------------------------------- 3. transcription
class Transcriber:
    """Thread-safe faster-whisper running on your own CPU. No API, no account."""

    def __init__(self, model_size="base", language=None, log=print):
        if importlib.util.find_spec("faster_whisper") is None:
            raise ClipperError("faster-whisper is not installed. Run:   pip install faster-whisper")
        from faster_whisper import WhisperModel
        threads = min(8, max(4, (os.cpu_count() or 4) - 2))
        log(f"Loading speech model '{model_size}' ({threads} CPU threads)...")
        self.model = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=threads)
        self.language = language
        self._lock = threading.Lock()

    def transcribe(self, audio: np.ndarray, language: Optional[str] = None) -> Tuple[List[Dict], Optional[str]]:
        use_lang = language if language is not None else self.language
        with self._lock:
            segments, info = self.model.transcribe(
                audio, language=use_lang, word_timestamps=True, vad_filter=True, beam_size=1
            )
            detected = use_lang
            if detected is None and getattr(info, "language_probability", 0) > 0.6:
                detected = info.language
                if self.language is None and language is None:
                    self.language = detected
            out = []
            for s in segments:
                words = [{"word": w.word.strip(), "start": float(w.start), "end": float(w.end)}
                         for w in (s.words or []) if w.word.strip()]
                out.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(), "words": words})
        return out, detected


def read_audio_slice(path: Path, start: float, dur: float) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", str(path),
           "-t", f"{dur:.3f}", "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


# --------------------------------------------------------------------------- 4. ranking
def text_score_detailed(words: List[Dict], a: float, b: float, extra: set) -> Tuple[float, List[str]]:
    ws = [w for w in words if a <= w["start"] <= b]
    if not ws:
        return 0.0, []
    toks = [re.sub(r"[^\w']", "", w["word"].lower()) for w in ws]
    text = " " + " ".join(toks) + " "
    vocab = EXCITE_WORDS | extra
    hits = sum(1 for v in vocab if f" {v} " in text)
    stretched = sum(1 for t in toks if re.search(r"(.)\1{2,}", t))
    repeats = sum(1 for i in range(1, len(toks)) if toks[i] and toks[i] == toks[i - 1])
    bangs = sum(w["word"].count("!") + w["word"].count("?") for w in ws)
    wps = len(ws) / max(b - a, 1.0)
    density = min(wps, 4.2) / 4.2
    score = (
        min(hits, 5) * 0.55
        + min(stretched, 3) * 0.35
        + min(repeats, 3) * 0.35
        + min(bangs, 4) * 0.20
        + density * 0.9
    )
    reasons: List[str] = []
    if hits >= 2 or repeats >= 2:
        reasons.append("Big Reaction")
    if stretched >= 1 or bangs >= 2:
        reasons.append("Hype Energy")
    if wps >= 2.6:
        reasons.append("Fast Commentary")
    return float(score), reasons


def text_score(words: List[Dict], a: float, b: float, extra: set) -> float:
    return text_score_detailed(words, a, b, extra)[0]


def viral_rating_10(total_score: float) -> float:
    """Convert raw multi-signal score into a clear 6.5..9.9 viral rating."""
    val = 6.4 + 3.5 * (1.0 - math.exp(-max(0.0, float(total_score)) / 4.2))
    return round(min(9.9, max(6.4, val)), 1)


def build_moment_description(reasons: List[str], viral_rating: float, text: str = "") -> str:
    """Create a concise, natural explanation of why this clip stands out."""
    rset = set(reasons or [])
    parts: List[str] = []
    if "Big Reaction" in rset:
        parts.append("strong emotional reaction")
    if "Hype Scream" in rset or "Hype Energy" in rset:
        parts.append("sharp peak in energy")
    if "Fast Commentary" in rset:
        parts.append("fast-paced storytelling")
    if "High Action" in rset:
        parts.append("high on-screen motion")

    if len(parts) >= 2:
        summary = f"Stands out for its {parts[0]} and {parts[1]}."
    elif len(parts) == 1:
        summary = f"Selected for a standout {parts[0]} that hooks viewers early."
    elif viral_rating >= 8.8:
        summary = "High engagement spike with strong pacing from start to finish."
    else:
        summary = "Engaging highlight with clear speech and strong audience hook."
    return summary


def snap_to_speech(a: float, b: float, segs: List[Dict], dur: float, length: float) -> Tuple[float, float]:
    """Start/end on sentence edges so the clip doesn't begin or end mid-word (length becomes +-4 s)."""
    st, en = a, b
    near = [s for s in segs if abs(s["start"] - a) <= 4.0]
    if near:
        st = max(0.0, min(near, key=lambda s: abs(s["start"] - a))["start"] - 0.2)
    near = [s for s in segs if abs(s["end"] - b) <= 4.0]
    if near:
        en = min(dur, min(near, key=lambda s: abs(s["end"] - b))["end"] + 0.3)
    if en - st < length * 0.6 or en - st > length + 6:
        return a, b
    return st, en


# --------------------------------------------------------------------------- 5. captions + render
def ass_time(t: float) -> str:
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs % 360000 // 6000:02d}:{cs % 6000 // 100:02d}.{cs % 100:02d}"


def pick_font(lang: Optional[str], user_font: Optional[str]) -> str:
    if user_font:
        return user_font
    if lang in NOTO:
        return "Nirmala UI" if sys.platform.startswith("win") else NOTO[lang]
    return "Arial"


def build_ass(words: List[Dict], font: str, dur: float, hook: str = "", caps: bool = True,
              effects: bool = True, emphasis: Optional[set] = None, max_words: int = 3,
              censor: bool = False, watermark: str = "", caption_style: str = "editorial",
              story_text: str = "", story_pos: str = "auto",
              story_y: Optional[int] = None,
              font_size: int = 84, caption_anim: str = "pop",
              caption_y: int = 480, primary_color: str = "",
              active_color: str = "", hot_color: str = "",
              outline_width: int = 7) -> str:
    """Studio-grade captions: custom fonts, 6 curated presets + custom colors, 5 keyframe animations,
    optional hook banner, 1-line story context, watermark, and progress bar."""
    emphasis = emphasis or set()
    # (primary_ass, active_ass, hot_ass, bar_ass, hook_bg_ass, border_style, default_outline)
    palettes = {
        "editorial":  ("&H00FFFFFF&", "&H51C4F5&", "&H5F5AFF&", "&H51C4F5&", "&H003CA9E5&", 1, 6),
        "hormozi":    ("&H00FFFFFF&", "&H4DD8FF&", "&H303BFF&", "&H4DD8FF&", "&H003BD8FF&", 1, 9),
        "cinema":     ("&H00F6F9FA&", "&H6DB8E8&", "&H5F7AE0&", "&H6DB8E8&", "&H001C1917&", 3, 14),
        "monochrome": ("&H00E4E4E7&", "&H00FFFFFF&", "&H51C4F5&", "&H00FFFFFF&", "&H00FAFAFA&", 1, 6),
        "ember":      ("&H00EDF7FF&", "&H3C92FB&", "&H4444EF&", "&H3C92FB&", "&H003C92FB&", 1, 7),
        "ice":        ("&H00FCFAF8&", "&HF8BD38&", "&H24BFFB&", "&HF8BD38&", "&H00F8BD38&", 1, 7),
        "yellow":     ("&H00FFFFFF&", "&H00FFFF&", "&H3B3BFF&", "&H00D4FF&", "&H0000D4FF&", 1, 8),
        "green":      ("&H00FFFFFF&", "&H44FF00&", "&H00FFFF&", "&H44FF00&", "&H0044FF00&", 1, 8),
        "cyan":       ("&H00FFFFFF&", "&HFFFF00&", "&H0066FF&", "&HFFFF00&", "&H00FFFF00&", 1, 8),
        "custom":     ("&H00FFFFFF&", "&H51C4F5&", "&H5F5AFF&", "&H51C4F5&", "&H003CA9E5&", 1, 7),
    }
    base_col, act_col, hot_col, bar_col, hook_bg, bstyle, def_out = palettes.get(
        caption_style, palettes["editorial"]
    )
    if primary_color:
        base_col = _hex_to_ass(primary_color, base_col)
    if active_color:
        act_col = _hex_to_ass(active_color, act_col)
        bar_col = act_col
    if hot_color:
        hot_col = _hex_to_ass(hot_color, hot_col)
    fsize = min(max(int(font_size or 84), 48), 124)
    ow = min(max(int(outline_width if outline_width is not None else def_out), 0), 16)
    if bstyle == 3:
        ow = max(ow, 12)
        out_col = "&H90121216&"
        back_col = "&H90121216&"
    else:
        out_col = "&H00000000&"
        back_col = "&H96000000&"
    cap_margin_v = min(max(int(caption_y or 480), 220), 960)
    cap_y_px = 1920 - cap_margin_v
    hook_txt_col = "&H00F6F9FA&" if caption_style == "cinema" else "&H000E0F12&"
    story_y_map = {"top": 245, "upper": 560, "middle": 960, "lower": 1220, "auto": 245}
    sy = int(story_y) if story_y is not None else story_y_map.get(story_pos, 960)
    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,{font},{fsize},{base_col},{base_col},{out_col},{back_col},-1,0,0,0,100,100,0,0,{bstyle},{ow},3,2,60,60,{cap_margin_v},1\n"
        f"Style: Hook,{font},68,{hook_txt_col},{hook_txt_col},{hook_bg},&H00000000,-1,0,0,0,100,100,2,0,3,18,0,8,70,70,390,1\n"
        f"Style: Story,{font},72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,7,3,5,44,44,0,1\n"
        f"Style: Mark,{font},40,&H66FFFFFF,&H66FFFFFF,&H80000000,&H00000000,-1,0,0,0,100,100,1,0,1,3,1,2,40,40,1830,1\n"
        "Style: Bar,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines: List[str] = []

    clean = []
    for w in words:
        t = re.sub(r"[{}\\]", "", w["word"]).strip()
        if t:
            key = re.sub(r"[^\w']", "", w["word"].lower())
            if censor:
                t = censor_word(t)
            clean.append({"t": t.upper() if caps else t, "s": w["start"], "e": w["end"],
                          "raw": w["word"], "hot": key in emphasis})
    chunks, cur = [], []
    mw = min(max(int(max_words or 3), 1), 5)
    for i, w in enumerate(clean):
        cur.append(w)
        gap = (clean[i + 1]["s"] - w["e"]) if i + 1 < len(clean) else 99
        chars = sum(len(x["t"]) for x in cur)
        if len(cur) >= mw or chars >= 17 or gap > 0.6 or re.search(r"[.?!,]$", w["raw"]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)

    anim_mode = caption_anim if caption_anim in VALID_CAPTION_ANIMS else "pop"
    anim_entry_map = {
        "pop": "{\\fscx76\\fscy76\\t(0,95,\\fscx110\\fscy110)\\t(95,180,\\fscx100\\fscy100)}",
        "slam": "{\\fscx138\\fscy138\\alpha&H90&\\t(0,105,\\fscx97\\fscy97\\alpha&H00&)\\t(105,175,\\fscx100\\fscy100)}",
        "slide": f"{{\\an2\\move(540,{cap_y_px + 34},540,{cap_y_px},0,135)\\fad(100,30)}}",
        "fade": "{\\fad(140,80)}",
        "karaoke": "{\\fscx88\\fscy88\\t(0,90,\\fscx100\\fscy100)}",
    }
    entry_tag = anim_entry_map[anim_mode]
    for ci, ch in enumerate(chunks):
        next_start = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else 1e9
        for i, w in enumerate(ch):
            ev_end = ch[i + 1]["s"] if i + 1 < len(ch) else min(w["e"] + 0.15, next_start)
            ev_end = max(ev_end, w["s"] + 0.08)
            parts = []
            for j, x in enumerate(ch):
                if j == i:
                    col = hot_col if x["hot"] else act_col
                    if anim_mode == "karaoke":
                        parts.append("{\\c" + col + "\\fscx112\\fscy112}" + x["t"] + "{\\c" + base_col + "\\fscx100\\fscy100}")
                    else:
                        parts.append("{\\c" + col + "}" + x["t"] + "{\\c" + base_col + "}")
                else:
                    parts.append(x["t"])
            prefix = entry_tag if i == 0 else (f"{{\\an2\\pos(540,{cap_y_px})}}" if anim_mode == "slide" else "")
            txt = prefix + " ".join(parts)
            lines.append(f"Dialogue: 1,{ass_time(w['s'])},{ass_time(ev_end)},Cap,,0,0,0,,{txt}")

    if hook:
        h = re.sub(r"[{}\\]", "", hook).strip()
        h = h.upper() if caps else h
        end = min(3.0, max(dur - 0.5, 1.0))
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(end)},Hook,,0,0,0,,"
                     "{\\fad(120,250)\\fscx88\\fscy88\\t(0,160,\\fscx100\\fscy100)}" + h)
    if story_text and story_text.strip():
        st = re.sub(r"[{}\\]", "", story_text).strip()
        st = re.sub(r"\s+", " ", st).strip()[:90]
        if censor:
            st = " ".join(censor_word(w) for w in st.split())
        if st:
            if len(st) > 48:
                mid = len(st) // 2
                sp_idx = st.rfind(" ", 0, mid + 6)
                if sp_idx > 10:
                    st = st[:sp_idx] + "\\N" + st[sp_idx + 1:]
                fs_tag = "\\fs54"
            elif len(st) > 34:
                fs_tag = "\\fs52"
            elif len(st) > 25:
                fs_tag = "\\fs62"
            else:
                fs_tag = ""
            lines.append(
                f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Story,,0,0,0,,"
                f"{{\\an5\\pos(540,{sy})\\fad(150,200){fs_tag}}}{st}"
            )
    if watermark.strip():
        wm = re.sub(r"[{}\\]", "", watermark).strip()[:40]
        if wm:
            lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Mark,,0,0,0,,{wm}")
    if effects:   # thin progress bar along the bottom that fills up as the clip plays
        ms = int(dur * 1000)
        lines.append(f"Dialogue: 3,{ass_time(0)},{ass_time(dur)},Bar,,0,0,0,,"
                     f"{{\\an7\\pos(0,1898)\\bord0\\shad0\\c{bar_col}\\p1\\clip(0,1898,6,1920)"
                     f"\\t(0,{ms},\\clip(0,1898,1080,1920))" + "}m 0 0 l 1080 0 1080 22 0 22")
    return head + "\n".join(lines) + "\n"


def _resolve_logo(logo_corner: str) -> Optional[Path]:
    """Return the circular Tex Clip logo badge path unless logo_corner is disabled."""
    if not logo_corner or logo_corner == "none":
        return None
    if LOGO_BADGE.is_file():
        return LOGO_BADGE
    if LOGO_SRC.is_file():
        try:
            vf = "scale=84:84:flags=lanczos,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='218*clip((41-hypot(X-41.5,Y-41.5))/1.5,0,1)'"
            r = run_cmd(["ffmpeg", "-y", "-v", "error", "-i", str(LOGO_SRC), "-vf", vf, str(LOGO_BADGE)])
            if r.returncode == 0 and LOGO_BADGE.is_file():
                return LOGO_BADGE
        except Exception:
            pass
        return LOGO_SRC
    return None


def _resolve_bg_video(bg_video: str) -> Optional[Path]:
    """Resolve an optional bottom gameplay/satisfying video path or fallback to bg_videos/."""
    p_str = (bg_video or "").strip().strip('"')
    if p_str:
        p = Path(p_str)
        if p.is_file():
            return p
    if BG_DIR.is_dir():
        for ext in ("*.mp4", "*.mov", "*.mkv", "*.webm"):
            files = sorted(BG_DIR.glob(ext))
            if files:
                return files[0]
    return None


def _cam_side(corner: str, cam_box: Optional[Dict] = None) -> str:
    if cam_box and cam_box.get("side") in ("left", "right"):
        return str(cam_box["side"])
    if corner.endswith(("-tr", "-mr", "-br")):
        return "right"
    return "left"


def _cam_crop(corner: str, cam_size: str, cam_box: Optional[Dict] = None) -> str:
    if cam_box and all(k in cam_box for k in ("x", "y", "w", "h")):
        scale_map = {"small": 0.94, "medium": 1.0, "wide": 1.08}
        sc = scale_map.get(cam_size, 1.0)
        bw = min(0.45, max(0.12, float(cam_box["w"]) * sc))
        bh = min(0.50, max(0.12, float(cam_box["h"]) * sc))
        cx = float(cam_box["x"]) + float(cam_box["w"]) / 2.0
        cy = float(cam_box["y"]) + float(cam_box["h"]) / 2.0
        bx = min(max(0.0, cx - bw / 2.0), max(0.0, 1.0 - bw))
        by = min(max(0.0, cy - bh / 2.0), max(0.0, 1.0 - bh))
        return f"crop=iw*{bw:.4f}:ih*{bh:.4f}:iw*{bx:.4f}:ih*{by:.4f}"
    cw, ch = CAM_SIZES.get(cam_size, CAM_SIZES["medium"])
    if corner.endswith("-ml"):
        by = max(0.0, 0.50 - ch / 2.0)
        return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:0:ih*{by:.3f}"
    if corner.endswith("-mr"):
        by = max(0.0, 0.50 - ch / 2.0)
        return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:iw*{1.0 - cw:.2f}:ih*{by:.3f}"
    if corner.endswith("-bl"):
        return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:0:ih*{1.0 - ch:.2f}"
    if corner.endswith("-tr"):
        return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:iw*{1.0 - cw:.2f}:0"
    if corner.endswith("-br"):
        return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:iw*{1.0 - cw:.2f}:ih*{1.0 - ch:.2f}"
    return f"crop=iw*{cw:.2f}:ih*{ch:.2f}:0:0"


def _write_yt_info_txt(out_dir: Path, clips: List[Dict]):
    yt_txt = [
        f"=== {c['file']} (Clip {idx}, {c['length']}s from {c['source_time']}"
        f"{' | ' + c['streamer'] if c.get('streamer') else ''}"
        f"{' | Viral ' + str(c['viral_rating']) + '/10' if c.get('viral_rating') else ''}) ===\n"
        f"TITLE:\n{c['yt_title']}\n\n"
        f"DESCRIPTION:\n{c['yt_description']}\n\n"
        f"TAGS:\n{c['yt_tags']}\n"
        for idx, c in enumerate(clips, 1)
    ]
    (out_dir / "youtube_upload_info.txt").write_text("\n".join(yt_txt), encoding="utf-8")


def render_clip(video: Path, start: float, end: float, words: List[Dict], out_file: Path,
                layout: str, font: str, caps: bool, with_subs: bool,
                hook: str = "", effects: bool = True, peak: float = 0.35,
                emphasis: Optional[set] = None, music_remove: bool = False,
                sfx: bool = False, censor: bool = False, hw_accel: bool = True,
                watermark: str = "", caption_style: str = "editorial",
                logo_corner: str = "tl", cam_size: str = "medium",
                bg_video: str = "", story_text: str = "",
                story_pos: str = "auto", story_y: Optional[int] = None,
                emoji_pop: bool = True, active_speaker: bool = False,
                bgm: str = "", bgm_volume: float = 0.18,
                cam_box: Optional[Dict] = None,
                font_size: int = 84, caption_anim: str = "pop",
                caption_y: int = 480, primary_color: str = "",
                active_color: str = "", hot_color: str = "",
                outline_width: int = 7, color_grade: str = "vivid",
                transition: str = "none",
                has_audio_hint: Optional[bool] = None) -> bool:
    """Cut [start,end] and render a fast hardware-accelerated 9:16 vertical clip with burned captions."""
    dur = end - start
    if layout == "auto":
        det_box: Dict = {}
        layout, _ = detect_best_layout(video, start, dur, bg_video, cam_box_out=det_box)
        if det_box and cam_box is None:
            cam_box = det_box
    # 30fps vertical output cuts filter + encode work in half on 60fps videos while staying smooth for Shorts/Reels
    out_fps = 30
    grade = _grade_filter(color_grade)
    rel = []
    for w in words:
        if with_subs and w["end"] > start and w["start"] < end:
            rel.append({"word": w["word"], "start": max(0.0, w["start"] - start),
                        "end": min(dur, w["end"] - start)})
    if story_text.strip() and story_pos == "auto" and story_y is None:
        story_y, _ = detect_empty_space_y(
            video, start, dur, layout, has_hook=bool(hook), has_subs=bool(rel)
        )
    use_ass = bool(rel) or bool(hook) or bool(story_text.strip()) or bool(watermark.strip()) or effects
    if use_ass:
        ass = build_ass(rel, font, dur, hook, caps, effects, emphasis, censor=censor,
                        watermark=watermark, caption_style=caption_style,
                        story_text=story_text, story_pos=story_pos, story_y=story_y,
                        font_size=font_size, caption_anim=caption_anim,
                        caption_y=caption_y, primary_color=primary_color,
                        active_color=active_color, hot_color=hot_color,
                        outline_width=outline_width)
        (out_file.parent / (out_file.stem + ".ass")).write_text(ass, encoding="utf-8")

    # zoom: slow push-in + punch on climax using fast_bilinear (no heavy Lanczos frame rebuilds)
    if effects:
        pulse = (f"0.07*min(1,max(0,(t-{peak:.2f}+0.15)/0.15))*max(0,min(1,1-(t-{peak:.2f})/0.5))")
        Z = f"(1+0.04*t/{max(dur, 1):.2f}+{pulse})"
    extra_inputs: List[str] = []
    next_in = 1
    if layout == "crop":
        # Force planar yuv420p BEFORE filtering to prevent NV12 hwaccel chroma green-screen bugs
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,"
            "crop='min(iw,trunc(ih*9/16/2)*2)':'min(ih,trunc(iw*16/9/2)*2)',"
            "scale=1080:1920:flags=bilinear,setsar=1"
        )
        if effects:
            g += f",scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:1920"
        g += f",{grade}[v0]"
    elif layout == "smart-crop":
        pan = detect_subject_pan(video, start, dur)
        cw = "min(iw,trunc(ih*9/16/2)*2)"
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,"
            f"crop='{cw}':'min(ih,trunc(iw*16/9/2)*2)':'clip(iw*({pan})-({cw})/2,0,iw-({cw}))':0,"
            "scale=1080:1920:flags=bilinear,setsar=1"
        )
        if effects:
            g += f",scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:1920"
        g += f",{grade}[v0]"
    elif layout == "frame":
        fg = f"[b]scale=960:1920:force_original_aspect_ratio=decrease:flags=bilinear,{grade}"
        if effects:
            fg += f",scale=w='trunc(iw*{Z}/2)*2':h='trunc(ih*{Z}/2)*2':eval=frame:flags=fast_bilinear"
        fg += ",crop='min(iw,1056)':'min(ih,1896)',pad=iw+12:ih+12:6:6:0xE5A93C,pad=iw+8:ih+8:4:4:0x0F1115"
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,split=2[a][b];"
            "[a]scale=270:480:force_original_aspect_ratio=increase:flags=bilinear,crop=270:480,boxblur=8:2,"
            "scale=1080:1920:flags=bilinear,eq=brightness=-0.12[bg];"
            f"{fg}[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]"
        )
    elif layout in ("split", "split-tl", "split-ml", "split-bl", "split-tr", "split-mr", "split-br"):
        use_box = cam_box if layout == "split" else None
        corner = layout
        if layout == "split" and use_box is None:
            use_box = detect_facecam_box(video, start, dur)
            if use_box is None:
                corner = detect_facecam_corner(video, start, dur)
        cam_crop = _cam_crop(corner, cam_size, use_box)
        side = _cam_side(corner, use_box)
        cx_frac = "0.60" if side == "left" else "0.40"
        gw = "min(iw,trunc(ih*1080/1232/2)*2)"
        gh = "min(ih,trunc(iw*1232/1080/2)*2)"
        bot_scale = (
            f"scale=w='trunc(1080*{Z}/2)*2':h='trunc(1232*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:1232"
            if effects
            else "scale=1080:1232:flags=bilinear"
        )
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,split=2[cam][game];"
            f"[cam]{cam_crop},scale=1080:688:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:688,"
            f"{grade}[top];"
            f"[game]crop='{gw}':'{gh}':'clip(iw*{cx_frac}-({gw})/2,0,iw-({gw}))':0,{bot_scale},"
            f"{grade}[bot];"
            "[top][bot]vstack=inputs=2,drawbox=x=0:y=688:w=1080:h=4:color=0xE5A93C:t=fill,setsar=1[v0]"
        )
    elif layout in ("pip", "pip-tl", "pip-ml", "pip-bl", "pip-tr", "pip-mr", "pip-br"):
        use_box = cam_box if layout == "pip" else None
        corner = layout
        if layout == "pip" and use_box is None:
            use_box = detect_facecam_box(video, start, dur)
            if use_box is None:
                corner = detect_facecam_corner(video, start, dur)
        cam_crop = _cam_crop(corner, cam_size, use_box)
        side = _cam_side(corner, use_box)
        cx_frac = "0.60" if side == "left" else "0.40"
        gw = "min(iw,trunc(ih*9/16/2)*2)"
        gh = "min(ih,trunc(iw*16/9/2)*2)"
        bg_scale = (
            f"scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:1920"
            if effects
            else "scale=1080:1920:flags=bilinear"
        )
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,split=2[cam][game];"
            f"[game]crop='{gw}':'{gh}':'clip(iw*{cx_frac}-({gw})/2,0,iw-({gw}))':0,{bg_scale},"
            f"{grade}[bg];"
            f"[cam]{cam_crop},scale=336:236:force_original_aspect_ratio=increase:flags=bilinear,crop=336:236,"
            f"{grade},pad=344:244:4:4:0xE5A93C[box];"
            "[bg][box]overlay=(W-w)/2:135,setsar=1[v0]"
        )
    elif layout == "podcast":
        half_scale = (
            f"scale=w='trunc(1080*{Z}/2)*2':h='trunc(960*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:960"
            if effects
            else "scale=1080:960:flags=bilinear"
        )
        hl = ""
        if active_speaker:
            l_expr, r_expr = detect_active_speaker_segments(video, start, dur)
            if l_expr:
                hl += f",drawbox=x=8:y=8:w=1064:h=944:color=0xE5A93C@0.92:t=10:enable='{l_expr}'"
            if r_expr:
                hl += f",drawbox=x=8:y=968:w=1064:h=944:color=0xE5A93C@0.92:t=10:enable='{r_expr}'"
        g = (
            f"[0:v]fps={out_fps},format=yuv420p,split=2[L][R];"
            f"[L]crop=iw/2:ih:0:0,scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960,{half_scale},"
            f"{grade}[top];"
            f"[R]crop=iw/2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960,{half_scale},"
            f"{grade}[bot];"
            f"[top][bot]vstack=inputs=2,drawbox=x=0:y=958:w=1080:h=4:color=0xE5A93C:t=fill{hl},setsar=1[v0]"
        )
    elif layout == "sludge":
        bg_path = _resolve_bg_video(bg_video)
        top_zoom = f",scale=w='trunc(1080*{Z}/2)*2':h='trunc(960*{Z}/2)*2':eval=frame:flags=fast_bilinear,crop=1080:960" if effects else ""
        if bg_path is not None:
            bg_idx = next_in
            next_in += 1
            extra_inputs += ["-stream_loop", "-1", "-i", str(bg_path.resolve())]
            g = (
                f"[0:v]fps={out_fps},format=yuv420p,scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960{top_zoom},"
                f"{grade}[top];"
                f"[{bg_idx}:v]fps={out_fps},format=yuv420p,scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960,"
                "eq=saturation=1.08[bot];"
                "[top][bot]vstack=inputs=2,drawbox=x=0:y=958:w=1080:h=4:color=0xE5A93C:t=fill,setsar=1[v0]"
            )
        else:
            g = (
                f"[0:v]fps={out_fps},format=yuv420p,split=2[m][amb];"
                f"[m]scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960{top_zoom},"
                f"{grade}[top];"
                "[amb]crop=iw*0.55:ih*0.55:(iw-iw*0.55)/2:(ih-ih*0.55)/2,"
                "scale=1080:960:force_original_aspect_ratio=increase:flags=bilinear,crop=1080:960,"
                "hflip,eq=brightness=-0.06:saturation=1.15[bot];"
                "[top][bot]vstack=inputs=2,drawbox=x=0:y=958:w=1080:h=4:color=0xE5A93C:t=fill,setsar=1[v0]"
            )
    else:  # blur: whole game visible in the middle, blurred copy fills the top and bottom
        fg = f"[b]scale=1080:1920:force_original_aspect_ratio=decrease:flags=bilinear,{grade}"
        if effects:
            fg += f",scale=w='trunc(iw*{Z}/2)*2':h='trunc(ih*{Z}/2)*2':eval=frame:flags=fast_bilinear"
        g = (f"[0:v]fps={out_fps},format=yuv420p,split=2[a][b];"
             "[a]scale=270:480:force_original_aspect_ratio=increase:flags=bilinear,crop=270:480,boxblur=8:2,"
             "scale=1080:1920:flags=bilinear,eq=brightness=-0.10[bg];"
             f"{fg}[fg];"
             "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]")
    v_cur = "[v0]"
    if transition == "fade" and dur > 1.2:
        fout_st = max(0.2, dur - 0.38)
        g += f";{v_cur}fade=t=in:st=0:d=0.35,fade=t=out:st={fout_st:.2f}:d=0.35[vtr]"
        v_cur = "[vtr]"
    elif transition == "flash" and dur > 1.0:
        ft0 = max(0.15, min(peak - 0.06, dur - 0.35))
        ft1 = min(dur - 0.05, ft0 + 0.22)
        g += f";{v_cur}eq=brightness='0.22*between(t,{ft0:.2f},{ft1:.2f})':eval=frame[vtr]"
        v_cur = "[vtr]"
    logo_path = _resolve_logo(logo_corner)
    if logo_path is not None:
        pos_map = {
            "tl": "36:40",
            "tr": "W-w-36:40",
            "bl": "36:H-h-56",
            "br": "W-w-36:H-h-56",
        }
        pos = pos_map.get(logo_corner, "36:40")
        logo_idx = next_in
        next_in += 1
        g += f";[{logo_idx}:v]scale=84:84[lg];{v_cur}[lg]overlay={pos}[vlogo]"
        v_cur = "[vlogo]"
        extra_inputs += ["-i", str(logo_path.resolve())]
    if emoji_pop:
        epath = _pick_reaction_emoji(rel, 0.0, dur, story_text)
        if epath is not None:
            t0 = max(0.35, min(peak - 0.15, max(dur - 1.5, 0.35)))
            t1 = min(dur - 0.15, t0 + 1.8)
            if t1 > t0 + 0.25:
                em_idx = next_in
                next_in += 1
                extra_inputs += ["-i", str(epath.resolve())]
                g += (
                    f";[{em_idx}:v]scale=136:136[em];"
                    f"{v_cur}[em]overlay=x=W-w-44:y='255-18*sin(min(1,(t-{t0:.2f})/0.25)*PI)':"
                    f"enable='between(t,{t0:.2f},{t1:.2f})'[vem]"
                )
                v_cur = "[vem]"
    if use_ass:
        fdir_arg = _fontsdir_filter_arg()
        g += f";{v_cur}ass={out_file.stem}.ass{fdir_arg}[v]"
        vmap = "[v]"
    else:
        vmap = v_cur

    beeps = [
        (max(0.0, w["start"]), min(dur, w["end"]))
        for w in rel
        if censor and re.sub(r"[^\w']", "", w["word"].lower()) in CENSOR_WORDS and w["end"] > w["start"]
    ]
    bgm_mode, bgm_path = _resolve_bgm(bgm)
    use_bgm = bgm_mode in ("auto", "file")
    has_audio = (
        bool(has_audio_hint)
        if has_audio_hint is not None
        else (True if not (beeps or sfx or use_bgm) else probe(video)[1])
    )
    norm_af = "dynaudnorm=f=150:g=15:p=0.90"
    if (beeps or sfx or use_bgm) and has_audio:
        a_chain = "[0:a]aformat=sample_rates=48000:channel_layouts=stereo"
        if music_remove:
            a_chain += ",stereotools=mlev=1:slev=0.18,highpass=f=100,lowpass=f=7500,afftdn=nf=-22"
        expr = ""
        if beeps:
            expr = "+".join(f"between(t,{s:.2f},{e:.2f})" for s, e in beeps)
            a_chain += f",volume=enable='{expr}':volume=0"
        a_chain += "[maina]"
        extra_af: List[str] = []
        if use_bgm:
            a_chain += ";[maina]asplit=2[voice_mix][voice_sc]"
            mix_inputs = ["[voice_mix]"]
            bvol = min(max(float(bgm_volume), 0.04), 0.45)
            if bgm_mode == "file" and bgm_path is not None:
                bgm_idx = next_in
                next_in += 1
                extra_inputs += ["-stream_loop", "-1", "-i", str(bgm_path.resolve())]
                extra_af.append(
                    f"[{bgm_idx}:a]atrim=0:{dur:.2f},asetpts=PTS-STARTPTS,"
                    f"aformat=sample_rates=48000:channel_layouts=stereo,volume={bvol:.2f}[bgm_raw]"
                )
            else:
                beat = (
                    f"({bvol:.3f}*(0.55*sin(2*PI*55*t)*exp(-7*mod(t,0.4615))"
                    f"+0.25*sin(2*PI*110*t)*exp(-10*mod(t+0.2307,0.4615))"
                    f"+0.18*sin(2*PI*165*t)*exp(-5*mod(t,0.923))))"
                )
                extra_af.append(f"aevalsrc='{beat}':s=48000:c=stereo:d={dur:.2f}[bgm_raw]")
            extra_af.append(
                "[bgm_raw][voice_sc]sidechaincompress=threshold=0.03:ratio=6:attack=25:release=350[bgm_duck]"
            )
            mix_inputs.append("[bgm_duck]")
        else:
            mix_inputs = ["[maina]"]
        if beeps:
            extra_af.append(
                f"aevalsrc='0.25*sin(2*PI*1000*t)':s=48000:c=stereo:d={dur:.2f},"
                f"volume=enable='not({expr})':volume=0[beep]"
            )
            mix_inputs.append("[beep]")
        if sfx:
            delay_ms = max(0, int(round((peak - 0.05) * 1000)))
            extra_af.append(
                "aevalsrc='0.32*sin(2*PI*(110-70*t/0.35)*t)*exp(-6*t)':s=48000:c=stereo:d=0.35,"
                f"adelay={delay_ms}|{delay_ms}[boom]"
            )
            mix_inputs.append("[boom]")
        g_full = ";".join([
            g, a_chain, *extra_af,
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=0:normalize=0,"
            f"{norm_af},afade=t=out:st={max(dur - 0.35, 0):.2f}:d=0.35[aout]",
        ])
        audio_args = ["-map", "[aout]"]
    else:
        g_full = g
        af = f"{norm_af},afade=t=out:st={max(dur - 0.35, 0):.2f}:d=0.35"
        if music_remove:
            af = "aformat=channel_layouts=stereo,stereotools=mlev=1:slev=0.18,highpass=f=100,lowpass=f=7500,afftdn=nf=-22," + af
        audio_args = ["-map", "0:a?", "-af", af]

    v_enc = _best_video_encoder() if hw_accel else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    def _build_cmd(enc: List[str], use_hwdec: bool = True) -> List[str]:
        hw_in = ["-hwaccel", "auto"] if (hw_accel and use_hwdec) else []
        return [
            "ffmpeg", "-y", "-v", "error", "-nostdin", *hw_in, "-ss", f"{start:.3f}", "-i", str(video.resolve()),
            *extra_inputs, "-t", f"{dur:.3f}", "-filter_complex", g_full,
            "-map", vmap, *audio_args, *enc, "-pix_fmt", "yuv420p", "-ar", "48000", "-ac", "2",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_file.name,
        ]
    r = subprocess.run(_build_cmd(v_enc, True), capture_output=True, text=True, cwd=str(out_file.parent))
    if r.returncode != 0 or not out_file.exists():
        # Retry cleanly with software decode + fast libx264 fallback
        r = subprocess.run(
            _build_cmd(["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"], False),
            capture_output=True, text=True, cwd=str(out_file.parent),
        )
    if r.returncode != 0 or not out_file.exists():
        raise ClipperError("ffmpeg could not make the clip:\n" + r.stderr.strip()[-400:])
    return bool(rel)


# --------------------------------------------------------------------------- main pipeline
def make_clips(source: str, out_dir, length: float = 35, count: int = 5,
               start=None, end=None, model: str = "base", language: Optional[str] = None,
               subtitles: bool = True, layout: str = "auto", max_height: int = 1080,
               cookies_from_browser: Optional[str] = None, font: Optional[str] = None,
               keywords: str = "", snap: bool = True,
               hook: str = "WAIT FOR IT...", effects: bool = True,
               auto_hook_title: bool = False, music_remove: bool = False,
               manual_clip: bool = False, sfx: bool = False,
               censor: bool = False, use_cache: bool = True,
               hw_accel: bool = True, watermark: str = "@TexClip",
               caption_style: str = "editorial", logo_corner: str = "tl",
               cam_size: str = "medium", bg_video: str = "",
               story_text: str = "", story_pos: str = "auto",
               auto_story: bool = True, emoji_pop: bool = True,
               active_speaker: bool = False, bgm: str = "",
               bgm_volume: float = 0.18, file_prefix: str = "clip",
               source_stem: str = "source", live_window: float = 3600.0,
               streamer_label: str = "",
               font_size: int = 84, caption_anim: str = "pop",
               caption_caps: bool = True, caption_y: int = 480,
               primary_color: str = "", active_color: str = "",
               hot_color: str = "", outline_width: int = 7,
               color_grade: str = "vivid", transition: str = "none",
               log: Callable[[str], None] = print,
               progress: Callable[[float], None] = lambda p: None,
               stage_cb: Optional[Callable[[str, str], None]] = None,
               on_clip: Optional[Callable[[Dict], None]] = None,
               transcriber=None) -> Dict:
    need_ffmpeg()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    start_s, end_s = parse_time(start), parse_time(end)
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ClipperError("End time must be after Start time.")
    extra = {k.strip().lower() for k in (keywords or "").split(",") if k.strip()}
    single_words = {w for w in (EXCITE_WORDS | extra) if " " not in w}

    def set_stage(st_id: str, detail: str = ""):
        if stage_cb is not None:
            try:
                stage_cb(st_id, detail)
            except Exception:
                pass

    # Stage 1: Reading video
    set_stage("reading", "Fetching video details and preparing source...")
    local = Path(source.strip().strip('"'))
    dl_offset = 0.0
    live_meta: Dict = {}
    if not re.match(r"https?://", source.strip()) and local.exists():
        if (start_s is not None and start_s < 0) or (end_s is not None and end_s < 0):
            raise ClipperError("Negative times like -10:00 are only for YouTube Live streams.")
        # Clean internal 12-hex upload prefix (e.g. "3ca08202ac87_My_Video" -> "My Video")
        clean_stem = re.sub(r"^[a-f0-9]{12}_", "", local.stem).replace("_", " ").strip() or local.stem
        video, title = local, clean_stem
        a0 = start_s or 0.0
        span = (end_s - a0) if end_s is not None else None
        progress(20)
    else:
        video, title = download_video(source.strip(), out_dir, max_height, start_s, end_s,
                                      cookies_from_browser, log, lambda p: progress(2 + p * 0.22),
                                      use_cache=use_cache, live_meta=live_meta,
                                      source_stem=source_stem, live_window=live_window,
                                      fast_live_audio=(not manual_clip))
        if live_meta.get("is_live"):
            a0 = float(live_meta.get("a0", 0.0))
            span = live_meta.get("span")
            dl_offset = float(live_meta.get("dl_offset", 0.0))
        else:
            a0, span = 0.0, None
            dl_offset = start_s or 0.0
    channel_name = (streamer_label or live_meta.get("channel") or title or "Creator").strip()[:48]
    progress(24)
    dur, has_audio = probe(video)
    if not has_audio:
        raise ClipperError("This video has no audio track, so Tex Clip cannot detect exciting moments.")
    a0 = min(a0, max(dur - 5, 0))
    span = min(span, dur - a0) if span else dur - a0
    audio_only_scan = bool(live_meta.get("audio_only_scan"))

    # Stage 2: Analyzing content (audio energy & excitement peaks)
    set_stage("analyzing", f"Scanning {fmt_time(span)} of audio for peak energy moments...")
    if manual_clip:
        win_dur = min(span, 180.0 if end_s is not None else float(length))
        length = win_dur
        hype, z_db = viral_audio_features(video, a0, win_dur)
        progress(38)
        cands = [(a0, a0 + win_dur, 5.0)]
        log(f"Manual clip mode: cutting 1 clip ({fmt_time(a0 + dl_offset)} - {fmt_time(a0 + win_dur + dl_offset)})...")
    else:
        length = min(float(length), max(span, 5.0))
        log(f"Scanning {fmt_time(span)} for the best {count} moments...")
        hype, z_db = viral_audio_features(video, a0, span)
        progress(38)
        n_cand = max(count * 2 + 2, count + 4) if subtitles else count
        cands = pick_windows(hype, length, n_cand)
        cands = [(a + a0, b + a0, sc) for a, b, sc in cands]
        log(f"Found {len(cands)} high-energy candidate moments.")

    # Parallel visual action scoring (3.5x faster than sequential)
    vis_scores: List[float] = [0.0] * len(cands)
    if not audio_only_scan and not manual_clip and cands:
        set_stage("analyzing", f"Measuring visual motion across {len(cands)} candidate segments...")
        with ThreadPoolExecutor(max_workers=min(4, len(cands))) as vis_pool:
            vis_scores = list(vis_pool.map(lambda c: visual_action_score(video, c[0], c[1]), cands))
    progress(46)

    # Stage 3: Finding interesting moments (speech transcription + viral scoring)
    set_stage("finding", f"Transcribing and ranking top {len(cands)} moments...")
    tr = transcriber
    if subtitles and tr is None:
        try:
            tr = Transcriber(model, language, log)
        except ClipperError as e:
            log(f"WARNING: {e}\n         -> making clips WITHOUT captions.")
        except Exception as e:
            log(f"WARNING: speech model failed to load ({e}). Making clips WITHOUT captions.")
    info = []
    for i, (a, b, asc) in enumerate(cands):
        item: Dict = {
            "a": a, "b": b, "audio": asc, "text": 0.0, "visual": vis_scores[i],
            "words": [], "segs": [], "lang": None, "reasons": [],
        }
        ia, ib = max(0, int((a - a0) / FRAME_SEC)), min(len(z_db), int((b - a0) / FRAME_SEC))
        if ib > ia and float(np.max(z_db[ia:ib])) >= 2.2:
            item["reasons"].append("Hype Scream")
        if tr is not None:
            set_stage("finding", f"Evaluating moment {i + 1} of {len(cands)}...")
            log(f"Analyzing moment {i + 1}/{len(cands)} ({fmt_time(a + dl_offset)})...")
            s0, s1 = max(0.0, a - 4.0), min(dur, b + 4.0)
            try:
                segs, lang = tr.transcribe(read_audio_slice(video, s0, s1 - s0), language=language)
            except Exception as e:
                log(f"  could not transcribe this moment ({e})")
                segs, lang = [], None
            for sg in segs:
                sg["start"] += s0
                sg["end"] += s0
                for w in sg["words"]:
                    w["start"] += s0
                    w["end"] += s0
                item["words"] += sg["words"]
            item["segs"], item["lang"] = segs, lang
            t_sc, t_reasons = text_score_detailed(item["words"], a, b, extra)
            item["text"] = t_sc
            item["reasons"].extend(r for r in t_reasons if r not in item["reasons"])
        if vis_scores[i] >= 0.45 and "High Action" not in item["reasons"]:
            item["reasons"].append("High Action")
        item["score"] = item["audio"] + item["text"] + item["visual"]
        item["reasons"] = item["reasons"][:3]
        info.append(item)
        progress(46 + 22 * (i + 1) / max(len(cands), 1))
    info.sort(key=lambda x: -x["score"])
    info = info[:1 if manual_clip else count]

    # Stage 4: Generating clips IN PARALLEL (up to 3x faster!) + cached source facecam detection
    set_stage("generating", f"Rendering {len(info)} vertical clips in parallel...")
    lang_used = next((x["lang"] for x in info if x["lang"]), language)
    use_font = pick_font(lang_used, font)
    # Warm up encoder selection & reaction stickers once on main thread
    if hw_accel:
        _best_video_encoder()
    if emoji_pop:
        _ensure_reaction_stickers()

    # Auto Smart layout planner: gives distinct, content-appropriate vertical framing variety across clips!
    shared_layout: Optional[str] = None
    shared_cam_box: Optional[Dict] = None
    auto_plan: List[str] = []
    if not audio_only_scan and info:
        first_a, first_b = info[0]["a"], info[0]["b"]
        if layout == "auto":
            det_box: Dict = {}
            detected_base, reason = detect_best_layout(video, first_a, first_b - first_a, bg_video, cam_box_out=det_box)
            shared_cam_box = det_box or None
            log(f"Detected framing: '{detected_base}' ({reason})")
            if detected_base == "split":
                auto_plan = ["split", "pip", "split", "frame", "smart-crop"]
            elif detected_base == "podcast":
                auto_plan = ["podcast", "smart-crop", "podcast", "blur", "frame"]
            elif detected_base == "crop":
                auto_plan = ["crop"]
            elif detected_base == "sludge":
                auto_plan = ["sludge"]
            else:
                # Widescreen gameplay / cinema / talking videos get diverse creator styles per clip
                auto_plan = ["frame", "smart-crop", "blur", "crop", "frame"]
        elif layout in ("split", "pip"):
            shared_cam_box = detect_facecam_box(video, first_a, first_b - first_a)

    done_lock = threading.Lock()
    done_count = [0]

    def _render_ranked_clip(rank: int, it: Dict) -> Tuple[int, Dict, Dict]:
        a, b = (snap_to_speech(it["a"], it["b"], it["segs"], dur, length) if (snap and not manual_clip and it["segs"])
                else (it["a"], it["b"]))
        name = f"{file_prefix}_{rank:02d}.mp4"
        ia, ib = max(0, int((a - a0) / FRAME_SEC)), min(len(z_db), int((b - a0) / FRAME_SEC))
        peak = ((ia + int(np.argmax(z_db[ia:ib]))) * FRAME_SEC + FRAME_SEC / 2 + a0 - a) if ib > ia else (b - a) * 0.35

        if audio_only_scan:
            sess = live_meta["dash_sess"]
            base_sq = int(live_meta["start_sq"])
            max_sq = int(live_meta["end_sq"])
            td = float(live_meta["td"])
            clip_s_sq = max(base_sq, base_sq + int(max(0.0, a - 4.0) // td))
            clip_e_sq = min(max_sq, base_sq + int(math.ceil((b + 4.0) / td)))
            log(f"Fetching HD video for clip {rank}/{len(info)} ({fmt_time(a + dl_offset)})...")
            clip_video = _download_dash_segments(
                sess["vfmt"], sess["afmt"], clip_s_sq, clip_e_sq, out_dir,
                f"{file_prefix}_{rank:02d}_src", audio_only=False,
            )
            local_shift = (clip_s_sq - base_sq) * td
            clip_dur, _ = probe(clip_video)
            ca = max(0.0, min(a - local_shift, max(clip_dur - 4.0, 0.0)))
            cb = min(clip_dur, max(ca + 3.0, b - local_shift))
            clip_dl_offset = clip_s_sq * td
            clip_words = [
                {"word": w["word"], "start": w["start"] - local_shift, "end": w["end"] - local_shift}
                for w in it["words"] if w["end"] > a - 0.5 and w["start"] < b + 0.5
            ]
            vis = visual_action_score(clip_video, ca, cb)
            if vis >= 0.45 and "High Action" not in it["reasons"]:
                it["reasons"] = (it["reasons"] + ["High Action"])[:3]
            it["score"] += vis
            chosen_layout = layout
            cam_box: Optional[Dict] = None
            if layout == "auto":
                det_box_local: Dict = {}
                det_l, _ = detect_best_layout(clip_video, ca, cb - ca, bg_video, cam_box_out=det_box_local)
                cam_box = det_box_local or None
                if det_l == "split":
                    live_cycle = ["split", "pip", "split", "frame", "smart-crop"]
                    chosen_layout = live_cycle[(rank - 1) % len(live_cycle)]
                elif det_l in ("frame", "blur", "smart-crop"):
                    live_cycle = ["frame", "smart-crop", "blur", "crop", "frame"]
                    chosen_layout = live_cycle[(rank - 1) % len(live_cycle)]
                else:
                    chosen_layout = det_l
            elif layout in ("split", "pip"):
                cam_box = detect_facecam_box(clip_video, ca, cb - ca)
        else:
            clip_video = video
            ca, cb = a, b
            clip_dl_offset = dl_offset
            clip_words = it["words"]
            if layout == "auto" and auto_plan:
                chosen_layout = auto_plan[(rank - 1) % len(auto_plan)]
            else:
                chosen_layout = shared_layout or layout
            cam_box = shared_cam_box if chosen_layout in ("split", "pip") else None

        log(f"Rendering clip {rank}/{len(info)} ({fmt_time(ca + clip_dl_offset)} - {fmt_time(cb + clip_dl_offset)})...")
        clip_hook = auto_hook(clip_words, ca, cb, extra, hook or "WAIT FOR IT...") if (auto_hook_title or hook.upper() == "AUTO") else hook
        if censor and clip_hook:
            clip_hook = " ".join(censor_word(w) for w in clip_hook.split())
        clip_story = (story_text or "").strip()
        if not clip_story and auto_story:
            clip_story = auto_story_caption(title, clip_words, ca, cb, extra, censor=censor)
        story_y = None
        if clip_story and story_pos == "auto":
            story_y, _ = detect_empty_space_y(
                clip_video, ca, cb - ca, chosen_layout, has_hook=bool(clip_hook), has_subs=(tr is not None)
            )
        got_subs = render_clip(
            clip_video, ca, cb, clip_words, out_dir / name, chosen_layout, use_font, caption_caps,
            tr is not None, clip_hook, effects, peak, single_words,
            music_remove=music_remove, sfx=sfx, censor=censor, hw_accel=hw_accel,
            watermark=watermark, caption_style=caption_style, logo_corner=logo_corner,
            cam_size=cam_size, bg_video=bg_video, story_text=clip_story,
            story_pos=story_pos, story_y=story_y, emoji_pop=emoji_pop,
            active_speaker=active_speaker, bgm=bgm, bgm_volume=bgm_volume,
            cam_box=cam_box, font_size=font_size, caption_anim=caption_anim,
            caption_y=caption_y, primary_color=primary_color,
            active_color=active_color, hot_color=hot_color,
            outline_width=outline_width, color_grade=color_grade, transition=transition,
            has_audio_hint=has_audio,
        )
        thumb_name = _make_thumbnail(out_dir / name, peak, cb - ca, out_dir / f"{Path(name).stem}_thumb.jpg")
        text = " ".join((censor_word(w["word"]) if censor else w["word"]) for w in clip_words if ca <= w["start"] <= cb)
        abs_start = ca + clip_dl_offset
        abs_end = cb + clip_dl_offset
        meta = build_youtube_meta(title, clip_hook, text, fmt_time(abs_start), rank,
                                  censor=censor, channel=watermark or "@TexClip", story_text=clip_story)
        v_rating = viral_rating_10(it["score"])
        why_interesting = build_moment_description(it.get("reasons", []), v_rating, text)
        clip_entry = {
            "file": name, "thumb": thumb_name, "length": round(cb - ca, 1),
            "source_start": round(abs_start, 1), "source_end": round(abs_end, 1),
            "source_time": fmt_time(abs_start), "source_end_time": fmt_time(abs_end),
            "score": round(it["score"], 2), "viral_rating": v_rating, "reasons": it.get("reasons", []),
            "why_interesting": why_interesting,
            "streamer": channel_name, "layout": chosen_layout, "cam_box": cam_box,
            "captions": got_subs, "hook": clip_hook, "story_text": clip_story, "story_pos": story_pos,
            "font": use_font, "font_size": font_size, "caption_style": caption_style,
            "caption_anim": caption_anim, "caption_caps": caption_caps, "caption_y": caption_y,
            "primary_color": primary_color, "active_color": active_color, "hot_color": hot_color,
            "outline_width": outline_width, "color_grade": color_grade, "transition": transition,
            "emoji_pop": emoji_pop, "active_speaker": active_speaker, "bgm": bgm, "bgm_volume": bgm_volume,
            "start_pct": round(min(max((a - a0) / max(span, 1.0), 0.0), 1.0), 4),
            "end_pct": round(min(max((b - a0) / max(span, 1.0), 0.0), 1.0), 4),
            "video_title": title, "text": text[:450], **meta,
        }
        rel_words = [
            w for w in clip_words if w["end"] > ca - 0.5 and w["start"] < cb + 0.5
        ]
        state_entry = {
            "file": name, "video_path": str(clip_video.resolve()), "a": ca, "b": cb,
            "dl_offset": clip_dl_offset, "peak": peak, "words": rel_words,
            "font": use_font, "font_size": font_size, "caption_anim": caption_anim,
            "caption_caps": caption_caps, "caption_y": caption_y,
            "primary_color": primary_color, "active_color": active_color, "hot_color": hot_color,
            "outline_width": outline_width, "color_grade": color_grade, "transition": transition,
            "single_words": sorted(single_words),
            "with_subs": (tr is not None), "effects": effects, "music_remove": music_remove,
            "sfx": sfx, "censor": censor, "hw_accel": hw_accel,
            "watermark": watermark, "logo_corner": logo_corner, "cam_size": cam_size,
            "cam_box": cam_box, "streamer": channel_name,
            "viral_rating": v_rating, "reasons": it.get("reasons", []),
            "why_interesting": why_interesting,
            "bg_video": bg_video, "title": title, "score": round(it["score"], 2),
            "text": text[:450], "hook": clip_hook, "story_text": clip_story,
            "story_pos": story_pos, "layout": chosen_layout,
            "caption_style": caption_style, "emoji_pop": emoji_pop,
            "active_speaker": active_speaker, "bgm": bgm, "bgm_volume": bgm_volume,
        }
        with done_lock:
            done_count[0] += 1
            cur_done = done_count[0]
        set_stage("generating", f"Rendered clip {cur_done} of {len(info)}...")
        progress(68 + 26 * cur_done / max(len(info), 1))
        if on_clip is not None:
            try:
                on_clip(clip_entry)
            except Exception:
                pass
        return rank, clip_entry, state_entry

    max_render_workers = min(3, max(1, len(info)))
    rendered_items: List[Tuple[int, Dict, Dict]] = []
    if max_render_workers == 1:
        for rank, it in enumerate(info, 1):
            rendered_items.append(_render_ranked_clip(rank, it))
    else:
        with ThreadPoolExecutor(max_workers=max_render_workers) as rpool:
            futs = [rpool.submit(_render_ranked_clip, rank, it) for rank, it in enumerate(info, 1)]
            for fut in futs:
                rendered_items.append(fut.result())

    rendered_items.sort(key=lambda x: x[0])
    results = [x[1] for x in rendered_items]
    state_entries: Dict[str, Dict] = {x[1]["file"]: x[2] for x in rendered_items}

    # Stage 5: Preparing previews & metadata
    set_stage("preparing", "Finalizing previews and export metadata...")
    progress(96)

    if audio_only_scan:
        try:
            video.unlink(missing_ok=True)
        except Exception:
            pass

    state_file = out_dir / "job_state.json"
    with _STATE_LOCK:
        existing_state = {}
        if state_file.is_file():
            try:
                existing_state = json.loads(state_file.read_text(encoding="utf-8")).get("clips", {})
            except Exception:
                existing_state = {}
        existing_state.update(state_entries)
        state_file.write_text(json.dumps({"clips": existing_state}, indent=2, ensure_ascii=False), encoding="utf-8")

    hype_curve = _downsample_curve(hype, 84)
    report = {
        "title": title, "channel": channel_name, "source": source,
        "duration": round(float(span), 1), "hype_curve": hype_curve, "clips": results,
    }
    if file_prefix == "clip":
        (out_dir / "clips.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        _write_yt_info_txt(out_dir, results)
    progress(100)
    log("Done!")
    return report


def reedit_clip(job_dir: Path, clip_file: str, overrides: Dict) -> Dict:
    """Re-render a single existing clip with new overlays/layout/audio in seconds without re-transcribing."""
    state_path = Path(job_dir) / "job_state.json"
    clips_path = Path(job_dir) / "clips.json"
    if not state_path.is_file() or not clips_path.is_file():
        raise ClipperError("Clip state not found for quick re-edit.")
    with _STATE_LOCK:
        state_data = json.loads(state_path.read_text(encoding="utf-8"))
    clips_state = state_data.get("clips", {})
    if clip_file not in clips_state:
        raise ClipperError(f"Clip '{clip_file}' not found in job state.")
    st = clips_state[clip_file]
    video = Path(st["video_path"])
    if not video.is_file():
        raise ClipperError("Original source video is no longer available for quick re-edit.")

    layout = overrides.get("layout", st.get("layout", "auto"))
    if layout not in VALID_LAYOUTS:
        layout = "auto"
    story_pos = overrides.get("story_pos", st.get("story_pos", "auto"))
    if story_pos not in VALID_STORY_POS:
        story_pos = "auto"
    caption_style = overrides.get("caption_style", st.get("caption_style", "editorial"))
    if caption_style not in VALID_CAPTION_STYLES:
        caption_style = "editorial"
    caption_anim = overrides.get("caption_anim", st.get("caption_anim", "pop"))
    if caption_anim not in VALID_CAPTION_ANIMS:
        caption_anim = "pop"
    color_grade = overrides.get("color_grade", st.get("color_grade", "vivid"))
    if color_grade not in VALID_COLOR_GRADES:
        color_grade = "vivid"
    transition = overrides.get("transition", st.get("transition", "none"))
    if transition not in VALID_TRANSITIONS:
        transition = "none"
    font = str(overrides.get("font", st.get("font", "Montserrat"))).strip() or st.get("font", "Arial")
    font_size = min(max(int(overrides.get("font_size", st.get("font_size", 84))), 48), 124)
    caption_caps = bool(overrides.get("caption_caps", st.get("caption_caps", True)))
    caption_y = min(max(int(overrides.get("caption_y", st.get("caption_y", 480))), 220), 960)
    outline_width = min(max(int(overrides.get("outline_width", st.get("outline_width", 7))), 0), 16)
    primary_color = str(overrides.get("primary_color", st.get("primary_color", ""))).strip()[:12]
    active_color = str(overrides.get("active_color", st.get("active_color", ""))).strip()[:12]
    hot_color = str(overrides.get("hot_color", st.get("hot_color", ""))).strip()[:12]
    story_text = str(overrides.get("story_text", st.get("story_text", "")))[:90].strip()
    hook = str(overrides.get("hook", st.get("hook", "")))[:60].strip()
    with_subs = bool(overrides.get("with_subs", st.get("with_subs", True)))
    emoji_pop = bool(overrides.get("emoji_pop", st.get("emoji_pop", True)))
    active_speaker = bool(overrides.get("active_speaker", st.get("active_speaker", False)))
    bgm = str(overrides.get("bgm", st.get("bgm", ""))).strip()
    bgm_volume = min(max(float(overrides.get("bgm_volume", st.get("bgm_volume", 0.18))), 0.04), 0.45)

    a, b = float(st["a"]), float(st["b"])
    try:
        vid_dur, has_audio_vid = probe(video)
    except Exception:
        vid_dur, has_audio_vid = b + 30.0, True
    trim_s = float(overrides.get("trim_start_delta", 0.0) or 0.0)
    trim_e = float(overrides.get("trim_end_delta", 0.0) or 0.0)
    if trim_s or trim_e:
        new_a = max(0.0, a + max(-8.0, min(8.0, trim_s)))
        new_b = min(vid_dur, b + max(-8.0, min(8.0, trim_e)))
        if new_b - new_a >= 4.0:
            a, b = new_a, new_b
    chosen_layout = layout
    cam_box = st.get("cam_box")
    if layout == "auto":
        det_box: Dict = {}
        chosen_layout, _ = detect_best_layout(video, a, b - a, st.get("bg_video", ""), cam_box_out=det_box)
        cam_box = det_box or None
    elif layout in ("split", "pip"):
        if cam_box is None:
            cam_box = detect_facecam_box(video, a, b - a)
    else:
        cam_box = None
    story_y = None
    if story_text and story_pos == "auto":
        story_y, _ = detect_empty_space_y(
            video, a, b - a, chosen_layout, has_hook=bool(hook), has_subs=with_subs
        )

    out_file = Path(job_dir) / clip_file
    got_subs = render_clip(
        video, a, b, st.get("words", []), out_file, chosen_layout, font,
        caption_caps, with_subs, hook, bool(st.get("effects", True)),
        float(st.get("peak", (b - a) * 0.35)), set(st.get("single_words", [])),
        music_remove=bool(st.get("music_remove", False)), sfx=bool(st.get("sfx", False)),
        censor=bool(st.get("censor", False)), hw_accel=bool(st.get("hw_accel", True)),
        watermark=st.get("watermark", "@TexClip"), caption_style=caption_style,
        logo_corner=st.get("logo_corner", "tl"), cam_size=st.get("cam_size", "medium"),
        bg_video=st.get("bg_video", ""), story_text=story_text, story_pos=story_pos,
        story_y=story_y, emoji_pop=emoji_pop, active_speaker=active_speaker,
        bgm=bgm, bgm_volume=bgm_volume, cam_box=cam_box,
        font_size=font_size, caption_anim=caption_anim, caption_y=caption_y,
        primary_color=primary_color, active_color=active_color, hot_color=hot_color,
        outline_width=outline_width, color_grade=color_grade, transition=transition,
        has_audio_hint=has_audio_vid,
    )
    thumb_name = _make_thumbnail(out_file, float(st.get("peak", (b - a) * 0.35)), b - a,
                                 Path(job_dir) / f"{Path(clip_file).stem}_thumb.jpg")
    censor_flag = bool(st.get("censor", False))
    dl_off = float(st.get("dl_offset", 0.0))
    abs_start = a + dl_off
    abs_end = b + dl_off
    meta = build_youtube_meta(
        st.get("title", "Stream"), hook, st.get("text", ""), fmt_time(abs_start),
        1, censor=censor_flag, channel=st.get("watermark", "@TexClip") or "@TexClip", story_text=story_text,
    )

    with _STATE_LOCK:
        state_data = json.loads(state_path.read_text(encoding="utf-8"))
        state_data.setdefault("clips", {}).setdefault(clip_file, {}).update({
            "a": a, "b": b, "with_subs": with_subs, "story_text": story_text, "story_pos": story_pos, "hook": hook,
            "layout": chosen_layout, "cam_box": cam_box, "font": font, "font_size": font_size,
            "caption_style": caption_style, "caption_anim": caption_anim, "caption_caps": caption_caps,
            "caption_y": caption_y, "primary_color": primary_color, "active_color": active_color,
            "hot_color": hot_color, "outline_width": outline_width, "color_grade": color_grade,
            "transition": transition, "emoji_pop": emoji_pop, "active_speaker": active_speaker,
            "bgm": bgm, "bgm_volume": bgm_volume,
        })
        state_path.write_text(json.dumps(state_data, indent=2, ensure_ascii=False), encoding="utf-8")

        report = json.loads(clips_path.read_text(encoding="utf-8"))
        updated_clip: Optional[Dict] = None
        for idx, c in enumerate(report.get("clips", [])):
            if c.get("file") == clip_file:
                c.update({
                    "length": round(b - a, 1),
                    "source_start": round(abs_start, 1),
                    "source_end": round(abs_end, 1),
                    "source_time": fmt_time(abs_start),
                    "source_end_time": fmt_time(abs_end),
                    "thumb": thumb_name, "layout": chosen_layout, "cam_box": cam_box,
                    "captions": got_subs, "with_subs": with_subs, "hook": hook, "story_text": story_text,
                    "story_pos": story_pos, "font": font, "font_size": font_size,
                    "caption_style": caption_style, "caption_anim": caption_anim,
                    "caption_caps": caption_caps, "caption_y": caption_y,
                    "primary_color": primary_color, "active_color": active_color,
                    "hot_color": hot_color, "outline_width": outline_width,
                    "color_grade": color_grade, "transition": transition,
                    "emoji_pop": emoji_pop, "active_speaker": active_speaker,
                    "bgm": bgm, "bgm_volume": bgm_volume, **meta,
                })
                updated_clip = c
                break
        if updated_clip is None:
            raise ClipperError(f"Clip '{clip_file}' not found in report.")
        clips_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        _write_yt_info_txt(Path(job_dir), report["clips"])
    zip_path = Path(job_dir) / "all_clips.zip"
    if zip_path.is_file():
        zip_path.unlink()
    return updated_clip


# --------------------------------------------------------------------------- command line
def main():
    ap = argparse.ArgumentParser(description="Make short vertical clips (with captions) from a long video/stream.")
    ap.add_argument("source", help="YouTube / Twitch / other video link, or a video file on your PC")
    ap.add_argument("--length", type=float, default=35, help="clip length in seconds (30, 35, 45, 60...) default 35")
    ap.add_argument("--count", type=int, default=5, help="how many clips to make (default 5)")
    ap.add_argument("--start", help="only look after this time, e.g. 1:00:00 (or -15:00 for live)")
    ap.add_argument("--end", help="only look before this time, e.g. 2:30:00 (or -10:00 for live)")
    ap.add_argument("--live-window", type=float, default=3600,
                    help="seconds to scan back from current LIVE edge when start/end are omitted (default 3600 = 1 hour)")
    ap.add_argument("--out", help="output folder (default: output/<video title>)")
    ap.add_argument("--model", default="small", help="speech model: tiny, base, small, medium (default small)")
    ap.add_argument("--language", help="speech language code: en, te, hi, ta ... (default: auto-detect)")
    ap.add_argument("--no-subs", action="store_true", help="skip captions (faster)")
    ap.add_argument("--layout", choices=list(VALID_LAYOUTS),
                    default="auto",
                    help="9:16 layout style (default auto = detects best layout for each video)")
    ap.add_argument("--max-height", type=int, default=1080, help="download quality cap (720/1080/1440/2160)")
    ap.add_argument("--cookies-from-browser", help="chrome, edge, firefox... (fixes YouTube sign-in checks)")
    ap.add_argument("--font", help="caption font name (default Arial / auto for Indian languages)")
    ap.add_argument("--keywords", default="", help="extra exciting words, comma separated")
    ap.add_argument("--exact", action="store_true", help="exact length (may cut mid-sentence)")
    ap.add_argument("--hook", default="WAIT FOR IT...",
                    help='title shown at the top for the first 3 seconds ("" = none, "AUTO" = generate per clip)')
    ap.add_argument("--story-text", default="",
                    help="persistent 1-line context text shown on the video, e.g. 'He got a new skin!'")
    ap.add_argument("--story-pos", choices=list(VALID_STORY_POS), default="auto",
                    help="vertical position for --story-text (auto, top, upper, middle, lower)")
    ap.add_argument("--no-auto-story", action="store_true",
                    help="disable automatic 1-line video context caption when --story-text is empty")
    ap.add_argument("--no-emoji-pop", action="store_true", help="turn off climax reaction emoji pop-up")
    ap.add_argument("--active-speaker", action="store_true",
                    help="highlight active speaker in 2-speaker podcast split")
    ap.add_argument("--bgm", default="", help="background music track in bgm/ or 'auto' for hype beat")
    ap.add_argument("--bgm-volume", type=float, default=0.18, help="BGM mix volume 0.04..0.45 (default 0.18)")
    ap.add_argument("--no-effects", action="store_true", help="turn off zoom punch-ins and the progress bar")
    ap.add_argument("--auto-hook", action="store_true", help="auto-generate a hook title from speech for each clip")
    ap.add_argument("--music-remove", action="store_true", help="reduce background music / isolate streamer voice")
    ap.add_argument("--manual", action="store_true", help="cut exact Start -> End range as a single clip")
    ap.add_argument("--sfx", action="store_true", help="add bass boom sound effect at the climax punch-in")
    ap.add_argument("--censor", action="store_true", help="bleep profanity in audio and mask it in captions")
    ap.add_argument("--no-cache", action="store_true", help="do not cache or reuse downloaded source video")
    ap.add_argument("--no-hw", action="store_true", help="force CPU libx264 instead of hardware GPU encoder")
    ap.add_argument("--watermark", default="@TexClip", help="channel @handle watermark shown on clips (\"\" = none)")
    ap.add_argument("--caption-style", choices=list(VALID_CAPTION_STYLES), default="editorial",
                    help="caption highlight preset (editorial, hormozi, cinema, monochrome, ember, ice, yellow, green, cyan)")
    ap.add_argument("--logo-corner", choices=["tl", "tr", "bl", "br", "none"], default="tl",
                    help="corner for small channel logo badge (tl, tr, bl, br, none)")
    ap.add_argument("--cam-size", choices=["small", "medium", "wide"], default="medium",
                    help="facecam crop size for split* and pip* layouts")
    ap.add_argument("--bg-video", default="",
                    help="optional bottom gameplay .mp4 path for sludge layout")
    a = ap.parse_args()
    out = a.out
    if not out:
        stem = Path(a.source).stem if Path(a.source).exists() else "clips"
        out = Path("output") / re.sub(r"[^\w\-]+", "_", stem)[:50]
    try:
        rep = make_clips(a.source, out, a.length, a.count, a.start, a.end, a.model, a.language,
                         not a.no_subs, a.layout, a.max_height, a.cookies_from_browser, a.font,
                         a.keywords, not a.exact, a.hook, not a.no_effects,
                         auto_hook_title=a.auto_hook, music_remove=a.music_remove,
                         manual_clip=a.manual, sfx=a.sfx, censor=a.censor,
                         use_cache=not a.no_cache, hw_accel=not a.no_hw,
                         watermark=a.watermark, caption_style=a.caption_style,
                         logo_corner=a.logo_corner, cam_size=a.cam_size, bg_video=a.bg_video,
                         story_text=a.story_text, story_pos=a.story_pos,
                         auto_story=not a.no_auto_story, emoji_pop=not a.no_emoji_pop,
                         active_speaker=a.active_speaker, bgm=a.bgm, bgm_volume=a.bgm_volume,
                         live_window=a.live_window,
                         log=lambda m: print(m, flush=True),
                         progress=lambda p: None)
    except ClipperError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"\n{len(rep['clips'])} clips saved in: {Path(out).resolve()}")
    for c in rep["clips"]:
        print(f"  {c['file']}  {c['length']}s  from {c['source_time']}  viral {c.get('viral_rating', '')}/10  score {c['score']}")


if __name__ == "__main__":
    main()
