# Stream Clipper (free, no API keys)

Paste a YouTube / Twitch link (or a video file from your PC) and get the best moments as
**vertical 9:16 clips (30 / 35 / 45 / 60 seconds) with captions**, ready to download and post to
Instagram Reels or YouTube Shorts.

Everything runs on your own computer. Nothing is uploaded anywhere. No paid service, no API key.

## One-time setup (Windows)

1. **Python** - install from https://www.python.org/downloads/  
   On the first screen tick **"Add python.exe to PATH"**.
2. **ffmpeg** - open *Command Prompt* and run: `winget install Gyan.FFmpeg`  
   Then close Command Prompt.
3. Unzip this folder, then **double-click `run.bat`**.  
   The first run installs the needed free tools (yt-dlp, faster-whisper) and opens the page in your browser.
   The first time you use captions it also downloads a speech model once (about 500 MB for "small").

Mac / Linux: install Python and ffmpeg (`brew install ffmpeg` / `sudo apt install ffmpeg`), then
`pip install -r requirements.txt` and `python3 app.py`.

## How to use

1. Paste the link. Pick the clip length and how many clips you want.
2. Click **Make clips**. Wait for the progress bar. Preview each clip and click **Download**.
3. Upload to Reels / Shorts.

**Tip for long streams:** a 4-hour stream is a huge download. Open *More options* and set
"only look after / before" (for example `1:00:00` to `2:00:00`) to test with one hour first.

## What the edit looks like (v2+)

- **9:16 reel format** (1080x1920):
  - **Game in middle + blur** (default): the game stays fully visible in the middle with a blurred copy filling the top and bottom.
  - **Fill screen (crop)**: zooms and crops to fill the whole 9:16 screen.
  - **Split-screen facecam + game** (`split`, `split-tl`, `split-bl`, `split-tr`, `split-br`): auto-detects (or lets you pick) the streamer's facecam corner for the top third and fills the bottom two-thirds with gameplay.
- **Powerful captions**: big bold text, 2-3 words at a time, pop-in animation, the word being spoken is highlighted yellow, and reaction words ("insane", "no way", "bro"...) are highlighted red.
- **Hook title** at the top for the first 3 seconds (default "WAIT FOR IT...", or auto-generated per clip from speech with `--auto-hook`).
- **Zoom punch-in** on the loudest moment plus a slow push-in all clip long, and a **progress bar** at the bottom that keeps people watching. Turn off with "Edit effects" (or `--no-effects`).
- **Viral audio tools**: optional bass-boom SFX at the climax (`--sfx`), profanity bleep + caption masking (`--censor`), and background music reduction / voice isolation (`--music-remove`).
- **Manual trimmer mode & caching**: cut an exact `Start -> End` slice as 1 clip (`--manual`), reuse downloaded videos automatically via `output/_cache` (disable with `--no-cache`), and use GPU hardware encoding when available (disable with `--no-hw`).
- Every clip also saves an `.ass` caption file you can open and restyle (font size, colours).

## How it chooses the "best moments"

1. It measures loudness over the whole stream (screaming, laughing, explosions, big reactions).
2. It takes the loudest moments and listens to only those (speech-to-text, so it stays fast).
3. It scores them again using speech and reaction words ("no way", "insane", "bro", "lol"...).
4. It cuts each clip so the big moment lands about a third of the way in, and starts/ends at sentence
   edges. Because of that, a "35 second" clip can be 31 to 39 seconds. Use `--exact` on the command
   line if you need exact length.

This is a smart rule-of-thumb, not magic. It is good at loud / reaction moments and weaker at quiet
funny moments. Always watch the clips and delete the weak ones. Add your own words with
`--keywords "word1,word2"`.

## Command line (optional)

    python clipper.py "https://www.youtube.com/watch?v=XXXX" --length 35 --count 5
    python clipper.py "https://www.twitch.tv/videos/123456" --length 60 --start 1:00:00 --end 2:00:00
    python clipper.py my_recording.mp4 --length 30 --language te

## Problems

- **"ffmpeg is not installed"** - do step 2 again, then close and reopen everything.
- **"This stream is LIVE right now"** - wait until it ends and use the replay link, or record it and use the file.
- **YouTube says "sign in to confirm you're not a bot"** - in *More options*, set Browser cookies to the browser where you are logged in.
- **Captions show empty boxes (Telugu/Hindi)** - the caption font is missing glyphs. Windows uses "Nirmala UI"
  automatically for Indian languages; otherwise install Noto Sans Telugu or pass `--font "Font Name"`.
- **Captions are wrong / missing** - use a bigger speech model (`small`), set the language, or choose clips with clear speech.
  Game sound and music can confuse speech-to-text.
- **Slow** - use the `tiny` speech model, `--no-subs`, or a shorter time range.

## Important: permission to post

This tool works on any link, but a public link does **not** give you the right to re-upload someone's stream.
Reposting without permission can lead to copyright strikes, no monetization, or rejected campaign
submissions. Use your own streams, creators who allow clipping, or campaign-provided footage.
