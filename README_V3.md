# SocialMediaDownloader V3 — Alpha 1
Facebook + Reddit | Quality-first | Windows-first

**Install this as an additive upgrade.** Every file in this package is new.
Do not delete or replace the existing src/, config/, requirements.txt, download.bat,
or README.md files. Instagram V2 remains separate.

## 1. Switch to the V3 development branch
In your existing repository's VS Code terminal, before copying these files:

    git status
    git fetch origin
    git switch --track origin/v3-development

If the local branch already exists, use `git switch v3-development` instead.
If Git reports uncommitted changes, commit or safely back them up first; do not discard them.
Check `git branch --show-current` and make sure it says `v3-development`.

## 2. Copy the complete package
Extract the ZIP directly into the existing repository root (alongside src/).
The package contains:

    v3/
        __init__.py
        __main__.py
        core.py
        engines.py
    tests/
        test_v3.py
    requirements-v3.txt
    setup_v3.bat
    download_v3.bat
    README_V3.md

No existing project file needs editing. The existing .gitignore already excludes
.venv/, archive/, downloads/, and __pycache__/.

## 3. Install once
Install Python 3.11+ if it is not already installed.
Double-click `setup_v3.bat` or run it from VS Code PowerShell:

    .\setup_v3.bat

It creates an isolated environment in .venv/v3, installs the V3 packages, checks
both engines, and runs offline regression tests. It does not change your
old Python environment.

For video/reel downloads, install FFmpeg **and FFprobe** and place them on PATH.
Use an official build linked from https://ffmpeg.org/download.html, then open a new
VS Code terminal and verify:

    ffmpeg -version
    ffprobe -version

Images can be downloaded without FFmpeg.

## 4. Run
Double-click download_v3.bat or use:

    .\download_v3.bat

Alternatively:
    .\.venv\v3\Scripts\python.exe -m v3

Paste a Facebook/Reddit link, choose images/videos/all and the date range.
Public/anonymous access is the default. If login is required and you are
authorized to access the content, optionally select your own browser session;
you may need to close that browser first. Browser cookie APIs can be restricted
by modern browsers. The app never asks for or stores your account password.

The program scans first and displays matching items, previously downloaded files,
new images, new videos, and the exact pending count in the discovered manifest.
Enter Y to confirm or N to cancel before media transfers begin.
During downloads the progress bar tracks processed / total, remaining, successful,
failed, skipped, average speed and estimated time. Video transfer speed/percent
shows when yt-dlp provides it. Failed and skipped items are included in processed,
but never counted as newly downloaded.

## 5. Features and behavior
- Facebook page/profile photos, albums and supported direct photo posts via gallery-dl.
- Direct Facebook video/reel URLs via yt-dlp, including supported watch/share links.
- Native Reddit subreddit/user listings, posts, images, carousels, and native video.
- Dates: new only, 7 days, 1/3/6/12 calendar months, everything, custom, latest N matching posts.
- Date boundaries are inclusive UTC calendar dates. Undated media are excluded from
  date-bounded queries and reported. A direct single post bypasses date filtering.
- Latest N refers to matching posts (not image count); all gallery files in those
  posts are retained. Dates plus stable extractor ordering are used where available.
- V3 keeps a persistent SQLite archive at archive/v3.sqlite3. Stable media keys
  prevent repeat transfers by default. If an archived file is removed or its size
  changes, it is eligible for download again. Existing Facebook media-ID filenames
  in downloads/facebook or gallery-dl/facebook are recognized when their images
  validate. Other custom V1 naming schemes are not automatically migrated.
- All successful downloads go to downloads/V3/platform/owner/Images or Videos.
  Images are preserved byte-for-byte from the extractor-provided CDN URL; no resizing
  or recompression. The program verifies image format/dimensions. For video, yt-dlp
  selects best available video/audio and FFmpeg merges where required without
  requesting re-encoding; FFprobe checks the resulting video stream.
  Actual dimensions (when known) are written to the archive.
- Images retry transient errors; video resume depends on yt-dlp/server support.
  Image failures restart the file. Rate limits stop the current run.
- A failed item is not archived. You may retry failed items once after a batch.
- Scanning is read-only with respect to media. Direct-image URLs are reused after
  confirmation; videos may need refreshed extraction. Signed URLs can expire.
- No cloud account, database server, Rust, or new frontend framework.

## 6. Important limitations — this is an alpha
No live Facebook/Reddit download was performed in the development environment.
The supplied code passes offline synthetic tests, not real-platform validation.
Pinned gallery-dl and yt-dlp releases were checked against upstream GitHub
documentation, but pip dependency installation was unavailable in the restricted
development environment. Windows .bat execution is not tested here.

Facebook profile/page extraction primarily discovers photos; it does **not**
guarantee enumeration of all historical videos/reels. Paste a direct video or reel
link instead. Reddit listing endpoints may be limited by platform history,
rate limits and authentication; "everything" means everything returned by the
supported extractor. Native Reddit-hosted images and video are supported; external
third-party links (e.g. external image galleries and non-native embedded videos) are
reported as unsupported rather than being scraped automatically.

The preview lists what is discoverable, not a guaranteed complete platform total.
A source can be unavailable, require authentication, have missing dates, or expose
only lower-resolution media. An original upload unavailable to the platform cannot
be recovered. There is no guaranteed 4K quality and no rate-limit bypass.
Profile scans can take time: scanning is necessary to confirm a real media count.
The V3 application is intended for content you own or are authorized to download.
Run one V3 instance at a time.

## 7. Test before merging
1. Run setup and confirm the offline tests pass.
2. Use your own authorized Facebook page or album; select Images and last 3 months.
   Confirm the preview count, cancel once, then repeat and download.
3. Repeat the same link. Existing files should be skipped.
4. Use your own authorized Reddit image/gallery post, then native video.
5. Test an authorized direct Facebook reel with FFmpeg installed.
6. Test custom date range and latest N on a profile.
7. Cancel during an active download and run the same source again.
8. Confirm downloaded image dimensions and video audio/resolution.
9. Do not merge main until the live acceptance tests pass.

Commit only the new files:

    git add v3 tests/test_v3.py requirements-v3.txt setup_v3.bat download_v3.bat README_V3.md
    git commit -m "Add isolated V3 Facebook and Reddit downloader"
    git push -u origin v3-development

## 8. Upstream projects
- gallery-dl 1.32.23: https://github.com/mikf/gallery-dl
- yt-dlp 2026.12.12: https://github.com/yt-dlp/yt-dlp
- Pillow: https://github.com/python-pillow/Pillow
- FFmpeg: https://ffmpeg.org/

V3 invokes the separate upstream extractors rather than copying their code.
Review upstream licenses and Windows redistribution obligations before distributing
a bundled installer or binaries to your followers. No third-party binaries are
included in this ZIP.
