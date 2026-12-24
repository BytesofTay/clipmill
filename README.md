# Clipmill

Turns long videos into captioned vertical clips, on your own computer.

Drop in a long video (podcast, stream, interview, talking-head). Clipmill transcribes it, has AI pick the moments most likely to perform, reframes them to 9:16 by tracking the speaker's face, burns in animated word-by-word captions and a hook, adds your branding, and can post the clips to YouTube Shorts, TikTok and Instagram Reels on a schedule.

## What it does

| Feature | How it works |
|---|---|
| AI finds the best clips | Claude reads the transcript and picks moments, writes hooks, titles, captions and hashtags. Without an API key, an offline scorer picks moments from hook phrases, pace and loudness. |
| Web editor with transcript | Click a word to jump, double-click to fix it, hide filler words, mark key words, set start/end from the transcript, drag trim handles on the timeline. |
| Caption styles | 10 bundled fonts, 5 animations (pop, word highlight, karaoke sweep, one word at a time, static), colours, outline, shadow, box behind the active word, position, words per line. |
| Framing (Fill with drag, Fit) | Face-tracked auto-reframe per shot, manual drag to reposition, or Fit (whole frame over a blurred copy). |
| Templates | 6 built-in looks plus your own: captions, hook box, watermark, logo, progress bar. |
| Agents that run around the clock | **Autopilot**: watches a folder, clips every new video with your template, and posts on a schedule (posts per day, posting window, gap between posts), optionally waiting for your approval. |
| Auto-posting | YouTube Data API, TikTok Content Posting API and the Instagram Graph API, with your own developer keys. |

Clip content you own or have permission to use (your own videos, clients, creator clipping programs).

Not included: generating brand-new videos from a text prompt.

## Install (about 10 minutes)

### 1. Install Python 3.10+ and ffmpeg

- **Windows**: install Python from https://www.python.org/downloads/ (tick "Add python.exe to PATH"). Then in PowerShell: `winget install Gyan.FFmpeg`, and open a new terminal.
- **macOS**: with Homebrew: `brew install python ffmpeg`
- **Linux**: `sudo apt install python3 python3-venv ffmpeg` (or your distro's equivalent)

Check with `ffmpeg -version` and `python --version` (or `python3 --version`).

### 2. Get the code and start it

```bash
git clone https://github.com/BytesofTay/clipmill.git
cd clipmill
```

Or choose **Code > Download ZIP** on GitHub and unzip it.

Double-click the launcher for your system. It creates a private Python environment, installs everything the first time, and opens the app in your browser.

- Windows: `start-windows.bat`
- macOS: `start-mac.command`. If Python 3.10+ or ffmpeg is missing, it installs them with Homebrew (and offers to install Homebrew). If macOS refuses to open it, open Terminal and run `bash start-mac.command` from inside the folder.
- Linux: `./start-linux.sh`

Or by hand:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py                      # opens http://localhost:8765
```

Options: `python run.py --port 9000 --no-browser`. Clipmill has no login, so keep it on this computer. If you do bind it to a trusted network with `--host 0.0.0.0`, add the address you will open with `--allow-host 192.168.1.20`.

### 3. First run

- The first project downloads the Whisper speech model (`small` is about 480 MB) and a tiny face detector. After that everything works offline except AI picking and posting.
- Transcription runs on your CPU (or NVIDIA GPU if you have one). On a laptop CPU, the `small` model takes roughly a quarter to half of the video's length. Pick `base` in Settings for speed, or `large-v3-turbo` if you have a GPU.

## Turn on the AI picker (recommended)

Get an API key at https://console.anthropic.com, then paste it in **Settings > Claude API key**. Clipmill sends only the transcript text (not your video) to Claude. The default model is Claude Sonnet 5.5; Opus 5.5 gives sharper picks, Haiku 5.5 is cheapest. A 1-hour podcast is a single request.

You can also set the key with the `ANTHROPIC_API_KEY` environment variable.

### Or pick through a modelmux gateway (optional)

[modelmux](https://github.com/BytesofTay/modelmux) is a small gateway that sits in front of OpenAI, Anthropic, Google and OpenRouter. Point Clipmill at one and the picker's request goes through it instead of straight to Claude:

- it chooses the model for the route you name (`quality`, `fast`, or a pinned `provider/model`)
- if a provider is down or rate-limited it retries, then falls back to the next one
- it checks the reply against Clipmill's clip schema before returning it
- each project page shows which model picked the moments and what the request cost

Start modelmux (`npm run dev`, with your provider keys in its `.env`), then in **Settings > AI moment picker** enter its address (for example `http://localhost:8787`) and press **Test connection**. The keys stay in modelmux; Clipmill only stores the address. If the gateway can't be reached or every model fails, Clipmill uses your Claude key if there is one, then the offline scorer.

Needs a modelmux version that accepts `timeout_ms` (older ones cut long transcripts off at 30 seconds).

## Connect your accounts

Everything is on the **Accounts** page, with the exact redirect URIs to copy. Summary:

**YouTube Shorts**
1. Google Cloud Console: create a project, enable **YouTube Data API v3**.
2. OAuth consent screen: External, add your Google account as a test user.
3. Credentials: create an OAuth client ID of type **Web application** with the redirect URI `http://localhost:8765/auth/youtube/callback`.
4. Paste the client ID and secret into Clipmill and click Connect.

Heads-up: Google locks uploads from unverified API projects to **private** until the project passes YouTube's API compliance audit. Until then, flip each upload to public in YouTube Studio, or apply for the audit. While the consent screen is in "Testing", Google also expires the login after 7 days, so reconnect weekly or publish the consent screen. The default quota allows about 100 uploads a day.

**TikTok**
1. https://developers.tiktok.com: create an app, add **Login Kit** (Desktop) and the **Content Posting API**.
2. Register the redirect URI `http://localhost:8765/auth/tiktok/callback/` (keep the trailing slash).
3. Scopes: `user.info.basic`, `video.upload`, `video.publish`.
4. Paste the client key and secret, click Connect.

Two posting modes:
- **Drafts** (default, works right away): the clip lands in your TikTok inbox and you tap post in the app.
- **Direct**: posts straight to your profile. Until TikTok audits your app, direct posts are limited to private viewing, and TikTok requires the account itself to be private. TikTok also caps API posts at roughly 15 per day per account.

**Instagram Reels**
1. Your Instagram must be a professional (Business or Creator) account linked to a Facebook Page.
2. Create a Meta app (Business type) and add **Instagram API with Facebook Login**.
3. In Graph API Explorer, generate a user token with `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`.
4. Paste it into Clipmill. Add your App ID and App secret to exchange it for a token that lasts about 60 days. Clipmill finds the linked Instagram account automatically.

Instagram allows up to 100 API-published posts per 24 hours.

## Autopilot

Settings live on the **Autopilot** page:
- **Watch folder** (default: `inbox/` next to this README). Copy a video in; when the file stops growing, Clipmill imports it and moves the original to `inbox/done/`.
- Template, number of clips, clip length.
- Platforms, and whether every clip waits for your OK in the **Posting queue**.
- Schedule: posts per day per platform, posting window (local time), minutes between posts.

Clipmill has to be running for Autopilot to work (leave the terminal open, or run it on an always-on machine).

## Tips

- Hover a clip card to play it. Clips are sorted by AI score.
- In the editor, edits save automatically; press **Render** to bake them into the MP4. The Post button unlocks once the latest edits are rendered.
- Space plays and pauses. With a word selected, Delete hides it from the captions.
- **Save style as template** in the editor turns your tweaks into a reusable template.
- Videos with no faces (screen recordings, gameplay) switch to Fit framing automatically.

## Troubleshooting

- **"ffmpeg isn't installed"**: install it (step 1) and open a new terminal so PATH updates.
- **"No such filter: 'ass'"**: your ffmpeg build lacks libass. Clipmill normally falls back to the copy bundled with `imageio-ffmpeg`, so re-run `pip install -r requirements.txt` and restart.
- **Links from YouTube fail or miss formats**: yt-dlp needs a JavaScript runtime for YouTube. Install [Deno](https://deno.com) and restart.
- **Transcription fails on an NVIDIA PC**: the GPU path needs cuBLAS and cuDNN 9 for CUDA 12. Install them, or choose CPU under Settings > Run on.
- **"Moments picked by the offline scorer" although you added a key**: the terminal shows why the Claude request failed.
- **Port already in use**: `python run.py --port 9000`, and update the redirect URIs on the Accounts page and in your developer consoles.
- **TikTok says redirect_uri mismatch**: the URI must match exactly, including the trailing slash.
- **Instagram token stopped working**: user tokens expire. Paste a fresh one (with App ID and secret for the 60-day version).
- **Clips cut mid-sentence**: raise the max length in Settings, or trim in the editor; the start/end handles snap to word boundaries (hold Alt to disable snapping).

## Where things live

```
run.py              start the app
clipmill/           Python backend (FastAPI)
  engine/           transcribe, pick moments, reframe, captions, render
  publish/          YouTube, TikTok, Instagram uploaders
  worker.py         background jobs
  scheduler.py      posting queue + Autopilot folder watcher
web/                the browser UI (plain HTML/CSS/JS)
assets/fonts/       caption fonts (SIL Open Font License / Apache 2.0, see assets/fonts/licenses)
assets/models/      OpenCV face cascade (Intel license, included in the file)
data/               created at runtime: database, projects, rendered clips, settings, account tokens
inbox/              default Autopilot watch folder
tests/              unit tests: python -m unittest discover -s tests
```

Account tokens and your API key are stored in plain text in `data/`, so keep that folder private. The server only listens on this computer (127.0.0.1) and refuses changes sent by other websites. Interactive API docs are at http://localhost:8765/api/docs.
