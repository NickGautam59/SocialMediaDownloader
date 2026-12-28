# SocialMediaDownloader V3 — Alpha 1

**Version:** `3.0.0-alpha.1`  
**Platform:** Windows-first | Facebook + Reddit | Highest available quality

V3 is an additive upgrade. The original Facebook/Instagram downloader remains available; Instagram V3 is not included yet.

## 🚀 Quick start

1. Install [Python 3.11 or newer](https://www.python.org/downloads/).
2. Clone this repository or extract its source ZIP from GitHub.
3. From the repository root, run `setup_v3.bat` once.
4. Run `download_v3.bat` whenever you want to download media.

In PowerShell:

```powershell
git clone https://github.com/NickGautam59/SocialMediaDownloader.git
cd SocialMediaDownloader
.\setup_v3.bat
.\download_v3.bat
```

For an existing checkout, fetch the updated branch instead of cloning again. V3 uses its own virtual environment at `.venv/v3` and does not replace the old environment. Setup installs the requirements, checks the extractor versions and runs offline tests.

For videos and reels, install both FFmpeg and FFprobe using a build linked from [ffmpeg.org](https://ffmpeg.org/download.html), add them to PATH, and verify in a fresh terminal:

```powershell
ffmpeg -version
ffprobe -version
```

Images work without FFmpeg.

## 📥 Download workflow

1. Select **Download media** and paste a supported Facebook or Reddit URL.
2. Choose all supported media, images only, or videos/reels only.
3. Select public access (default) or an authorized browser session if needed.
4. For Facebook listings, choose fast date cutoff or complete history discovery.
5. Select the date range. Direct links bypass date filtering.
6. Downloads begin as eligible media are discovered — no up-front counting or confirmation wait.

Live progress shows discovered, processed, downloaded, skipped and failed items, speed and elapsed time. The exact total, remaining count and overall ETA are not known in streaming mode because the full list is not enumerated beforehand. Individual video progress is available when the engine reports it. At the end, V3 displays a summary and offers to retry failures once when appropriate.

## 📅 Range options

- Only new media (skip archived files)
- Last 7 days
- Last 1, 3, 6 or 12 calendar months
- Everything accessible
- Custom inclusive UTC date range
- Latest N matching posts, in extractor discovery order

Undated media are excluded from date-bounded queries. Fast Facebook date cutoff can miss out-of-order photos; use complete history discovery when completeness matters more than speed.

## 💎 Supported media and quality

- Facebook page/profile photos, albums and supported direct photo posts through gallery-dl.
- Supported direct Facebook video and reel URLs through yt-dlp.
- Native Reddit subreddit/user listings, posts, images, carousels and native videos.
- Images are saved from the extractor-provided URL without resizing or recompression; image format and dimensions are validated.
- Videos use the best available video/audio formats, merged with FFmpeg where required, without requesting re-encoding. FFprobe checks the resulting video stream.
- Actual available quality depends on what the platform exposes; 4K and original uploads are not guaranteed.

## 🛡️ Archive and storage

Downloads are organized in `downloads/V3/<platform>/<owner>/Images` or `Videos`.

The persistent SQLite archive at `archive/v3.sqlite3` helps prevent repeated downloads. Only successfully saved media are recorded; missing or size-changed files can be downloaded again. Supported existing Facebook media-ID filenames in legacy output folders can be recognized when their images validate; other custom legacy naming schemes are not automatically migrated.

V3 keeps prior versions and their files intact. Keep the archive if you want to skip previously downloaded media. Run one V3 instance at a time.

## ⚠️ Alpha limitations and responsible use

- Profile/page discovery primarily exposes Facebook photos. Use direct reel or video links for supported Facebook videos.
- Reddit history, authentication, rate limits and extractor capabilities can limit results. External third-party media are not downloaded automatically.
- Large profiles may take time to discover the first matching item. Streaming reduces the delay caused by pre-counting, but the platform still controls availability and response times.
- Public access is the default. For authorized content requiring login, select your own existing browser session; browser cookie restrictions may prevent access. The program does not ask for or store your password.
- Use only content you own or have permission to download. Respect platform terms, creators' rights and access restrictions.
- Never commit downloads, archives, logs, credentials, cookies or session files.

## 🧪 Testing and maintenance

Setup runs the regression tests. You can rerun them with:

```powershell
.\.venv\v3\Scripts\python.exe -m unittest discover -s tests -v
```

The UI update passed 26 offline regression tests in the development environment, and the maintainer reported successful real-world use on Windows. This is still an alpha: behavior may vary by platform, account, link and extractor version.

V3 uses `v3/__main__.py` for the interface, `v3/core.py` for range and archive logic, `v3/direct.py` and `v3/direct_worker.py` for streaming discovery, and `v3/engines.py` for the download adapters.

## 🙏 Upstream projects

- [gallery-dl](https://github.com/mikf/gallery-dl)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [Pillow](https://github.com/python-pillow/Pillow)
- [FFmpeg](https://ffmpeg.org/)

The pinned extractor versions are listed in `requirements-v3.txt`. Review upstream licenses and redistribution obligations before bundling third-party binaries. No third-party binaries are included in this source release.
