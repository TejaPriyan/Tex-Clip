# Tex Clip — Turn Long Videos Into Viral Moments

**Tex Clip** is an AI-powered video clipping studio that turns long YouTube videos, livestreams, and local recordings into short, engaging **9:16 vertical clips** with automatic word-highlighted captions, custom fonts, smart framing, and instant editing.

## Features

- **Paste YouTube Link or Upload Video:** Supports YouTube videos, YouTube Live streams, Twitch VODs, and local MP4/MOV/MKV/WEBM uploads.
- **Smart Highlight Detection:** Combines multi-signal audio energy peaks, vocal excitement, visual motion scoring, and local Whisper transcription (`faster-whisper`) to locate standout moments across the video.
- **Auto Smart & Custom 9:16 Formats:** Automatically varies framing or lets you pick `Streamer Split` (with facecam zone detector), `Cinema Frame`, `Blur Fill`, `Full Screen`, or `Podcast 50/50`.
- **Custom Fonts & Live Text Customization:** Ships with 11 studio creator fonts (`Montserrat`, `Bebas Neue`, `Anton`, `Poppins`, `Oswald`, `Playfair Display`, `Bangers`, `Space Grotesk`, `Syne`, `Rubik`, `Outfit`) plus `.ttf`/`.otf` custom font upload, custom colors, headline/caption positioning, and live preview overlays.
- **Fast Parallel Rendering:** Hardware-accelerated H.264 encoding (QuickSync / NVENC / AMF / fast x264 fallback) with parallel multi-clip rendering.
- **Built-In Clip Editor & My Clips Vault:** Preview clips in a full lightbox, trim start/end times, change styles/fonts in seconds without re-transcribing, and download individual MP4s or all clips as `.zip`.

## Quick Start (Local)

### Prerequisites
- Python 3.10+
- FFmpeg (`winget install Gyan.FFmpeg` on Windows, `brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Linux)
- Node.js 20+ (only needed to rebuild the React frontend)

### Run Locally
```bash
# 1. Build frontend
cd stream_clipper/frontend
npm install
npm run build

# 2. Install Python dependencies & launch Tex Clip
cd ..
pip install -r requirements.txt
python app.py
```
On Windows, you can also double-click `stream_clipper/run.bat`.

## Deploy with Docker / Railway

This repository includes a multi-stage `Dockerfile` and `railway.json` configured with `/health` checks and dynamic `$PORT` binding.
