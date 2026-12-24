# Stage 1: Build React + Framer Motion frontend
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend
COPY stream_clipper/frontend/package.json stream_clipper/frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY stream_clipper/frontend/ ./
RUN npm run build

# Stage 2: Production Python + FFmpeg + Whisper + yt-dlp runtime
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TEXCLIP_PUBLIC=1 \
    TEXCLIP_NO_BROWSER=1 \
    PORT=8765

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    nodejs \
    fontconfig \
    fonts-dejavu-core \
    fonts-liberation \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/stream_clipper

COPY stream_clipper/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY stream_clipper/app.py ./app.py
COPY stream_clipper/clipper.py ./clipper.py
COPY stream_clipper/branding ./branding
COPY stream_clipper/fonts ./fonts
COPY --from=frontend-builder /app/web_dist ./web_dist

RUN mkdir -p bgm bg_videos output && \
    cp -n fonts/*.ttf /usr/local/share/fonts/ 2>/dev/null || true && \
    fc-cache -f

EXPOSE 8765

CMD ["python", "app.py", "--no-browser"]
