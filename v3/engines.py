"""Thin adapters around gallery-dl and yt-dlp; no third-party extractor reimplementation."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

from .core import Asset, IMAGES, VIDEOS, destination, host_matches, parse_date, platform_for

class EngineError(RuntimeError):
    pass

class RateLimited(EngineError):
    pass

@dataclass
class Scan:
    items: list[Asset] = field(default_factory=list)
    ignored: int = 0
    warnings: list[str] = field(default_factory=list)

def _run_json(command: list[str], timeout: int = 1800):
    """Only use stdout as JSON. Never print signed URLs, cookies or full commands."""
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise EngineError("Scan timed out. Try a smaller source or retry later.") from exc
    text = result.stderr.lower()
    if "429" in text or "too many requests" in text or "rate limit" in text:
        raise RateLimited("Platform rate limit reached. Wait before trying again.")
    if result.returncode:
        if "403" in text or "401" in text or "login" in text or "permission" in text:
            raise EngineError("Platform denied access or requires authentication. Check the link and your permitted access.")
        raise EngineError(f"Extractor failed (exit code {result.returncode}). Check engine installation and link.")
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError) as exc:
        raise EngineError("Extractor did not return valid JSON. Check the engine version.") from exc
    if "error:" in text or "[error]" in text:
        warning = "Extractor reported an error. Preview may be incomplete."
    else:
        warning = ""
    return data, warning

def _allowed_image(url: str) -> bool:
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    return (p.scheme == "https" and not p.username and not p.password and p.port in (None, 443)
            and (host_matches(host, "fbcdn.net") or host_matches(host, "fbsbx.com")
                 or host in {"i.redd.it", "preview.redd.it", "external-preview.redd.it"}))

def _video_source(url: str, platform: str) -> bool:
    try:
        return platform_for(url) == platform
    except ValueError:
        return False

def browser_args(browser: str | None) -> list[str]:
    if not browser:
        return []
    if browser not in {"chrome", "edge", "brave", "firefox"}:
        raise ValueError("Unsupported browser.")
    return ["--cookies-from-browser", browser]

def gallery_command(platform: str, url: str, browser: str | None = None, date_after: str | None = None) -> list[str]:
    command = [
        sys.executable, "-m", "gallery_dl", "--config-ignore", "--no-input",
        "--resolve-json" if platform == "facebook" else "--dump-json",
        "-o", "extractor.retries=2", "-o", "extractor.timeout=30",
        "-o", f"extractor.{platform}.videos=ytdl",
        "-o", f"extractor.{platform}.sleep-request=1.5-3.0",
    ]
    if platform == "reddit":
        command += ["-o", "extractor.reddit.comments=0", "-o", "extractor.reddit.previews=false",
                    "-o", "extractor.reddit.selftext=false", "-o", "extractor.reddit.recursion=0"]
    if date_after:
        command += ["--date-after", date_after]
    command += browser_args(browser) + ["--", url]
    return command

def first_value(meta: dict, *keys, default=None):
    for key in keys:
        if meta.get(key) not in (None, ""):
            return meta[key]
    return default

def parse_gallery(platform: str, records) -> Scan:
    if not isinstance(records, list):
        raise EngineError("Unexpected gallery-dl manifest format.")
    result = Scan()
    for entry in records:
        if not isinstance(entry, list) or not entry:
            continue
        if entry[0] == -1:
            result.warnings.append("An extraction error occurred; the preview may be incomplete.")
            continue
        if entry[0] == 6:  # unresolved external queue (not a native media file)
            result.ignored += 1
            continue
        if entry[0] != 3 or len(entry) < 3 or not isinstance(entry[2], dict):
            continue
        _, url, meta = entry[:3]
        if not isinstance(url, str):
            result.ignored += 1
            continue
        if meta.get("category") not in (None, platform):
            result.ignored += 1
            continue
        day = parse_date(first_value(meta, "created_utc", "date", "timestamp"))
        post = str(first_value(meta, "id", "post_id", default=""))
        owner = str(first_value(meta, "username", "author", "subreddit", default="Unknown"))
        ext = str(meta.get("extension") or Path(urlsplit(url).path).suffix.lstrip(".")).lower()
        if url.startswith("ytdl:"):
            source = url[5:]
            if not _video_source(source, platform) or not post:
                result.ignored += 1
                continue
            key = f"{platform}:video:{post}"
            result.items.append(Asset(key, platform, post, "video", source, day, owner, "mp4"))
        elif ext in IMAGES and _allowed_image(url):
            if platform == "facebook":
                if not post:
                    result.ignored += 1
                    continue
                key = f"facebook:photo:{post}"
            else:
                # Reddit's stable media filename identifies an image even in a crosspost.
                path = urlsplit(url).path
                if not path or path == "/":
                    result.ignored += 1
                    continue
                key = f"reddit:image:{path}"
                post = post or path
            result.items.append(Asset(key, platform, post, "image", url, day, owner, ext,
                                      post if platform == "facebook" else ""))
        else:
            # Do not silently save audio-only/video-only files or external thumbnails.
            result.ignored += 1
    result.warnings = list(dict.fromkeys(result.warnings))
    return result

def _direct_facebook_video(url: str) -> bool:
    p = urlsplit(url)
    return ((p.hostname or "") == "fb.watch" or "/reel/" in p.path or
            "/reels/" in p.path or "/videos/" in p.path or "/share/v/" in p.path or
            "/share/r/" in p.path or p.path.rstrip("/") == "/watch")

def ytdlp_base(browser: str | None = None) -> list[str]:
    return [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
            "--no-warnings", "--socket-timeout", "30", "--retries", "2",
            "--sleep-requests", "1.5"] + browser_args(browser)

def scan_video(platform: str, url: str, browser: str | None = None) -> Scan:
    info, warning = _run_json(ytdlp_base(browser) + ["--dump-single-json", "--skip-download", "--", url])
    if not isinstance(info, dict) or info.get("_type") in {"playlist", "multi_video"}:
        raise EngineError("This link did not resolve to a single video.")
    if not info.get("id") or not info.get("formats"):
        raise EngineError("Extractor did not find a downloadable video.")
    if not any(f.get("vcodec") not in (None, "none") for f in info["formats"] if isinstance(f, dict)):
        raise EngineError("No video stream was exposed.")
    post = str(info["id"])
    day = parse_date(first_value(info, "timestamp", "release_timestamp", "upload_date"))
    owner = str(first_value(info, "uploader", "channel", default="Unknown"))
    return Scan([Asset(f"{platform}:video:{post}", platform, post, "video", url, day, owner)],
                warnings=[warning] if warning else [])

def scan_source(platform: str, url: str, browser: str | None = None, date_after: str | None = None) -> Scan:
    if platform_for(url) != platform:
        raise ValueError("Platform and URL do not match.")
    if (platform == "facebook" and _direct_facebook_video(url)) or urlsplit(url).hostname == "v.redd.it":
        return scan_video(platform, url, browser)
    records, warning = _run_json(gallery_command(platform, url, browser, date_after))
    result = parse_gallery(platform, records)
    if warning:
        result.warnings.append(warning)
    # An empty error manifest is not a successful "nothing new" response.
    if not result.items and result.warnings:
        raise EngineError("Extraction returned errors without accessible media. Try a permitted link or session.")
    return result

class CDNRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_image(newurl):
            raise EngineError("Image redirected outside the supported media hosts.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def check_image(path: Path) -> tuple[str, str]:
    from PIL import Image
    with Image.open(path) as image:
        fmt, dimensions = image.format, image.size
        image.verify()
    with Image.open(path) as image:
        image.load()
    extensions = {"JPEG":"jpg", "PNG":"png", "WEBP":"webp", "GIF":"gif",
                  "AVIF":"avif", "BMP":"bmp", "TIFF":"tiff"}
    if fmt not in extensions:
        raise EngineError("Downloaded response was not a supported image.")
    return extensions[fmt], f"{dimensions[0]}x{dimensions[1]}"

def download_image(root: Path, item: Asset, on_bytes=lambda n: None) -> tuple[Path, str]:
    """Store the exact CDN bytes, validating the image before atomically publishing it."""
    if not _allowed_image(item.url):
        raise EngineError("Unsupported image host.")
    part = root / "archive" / "v3-partials" / (item.token + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    opener = build_opener(CDNRedirects())
    request = Request(item.url, headers={"User-Agent":"Mozilla/5.0",
                      "Referer": "https://www.facebook.com/" if item.platform == "facebook"
                      else "https://www.reddit.com/", "Accept-Encoding":"identity"})
    for attempt in range(3):
        try:
            with opener.open(request, timeout=45) as response, part.open("wb") as output:
                expected = response.headers.get("Content-Length")
                received = 0
                while chunk := response.read(128 * 1024):
                    output.write(chunk)
                    received += len(chunk)
                    on_bytes(len(chunk))
                if not received or (expected and int(expected) != received):
                    raise EngineError("Incomplete image transfer.")
            ext, quality = check_image(part)
            target = destination(root, item, ext)
            target.parent.mkdir(parents=True, exist_ok=True)
            part.replace(target)
            return target, quality
        except HTTPError as exc:
            part.unlink(missing_ok=True)
            if exc.code == 429:
                raise RateLimited("CDN rate limit reached. Stop and retry later.") from exc
            if exc.code in {401, 403, 404} or attempt == 2:
                raise EngineError(f"Image request failed (HTTP {exc.code}). Refresh the source and try again.") from exc
        except (OSError, URLError, ValueError, EngineError) as exc:
            part.unlink(missing_ok=True)
            if attempt == 2:
                raise EngineError("Image could not be downloaded or validated.") from exc
        time.sleep(2 ** attempt)
    raise EngineError("Image transfer failed.")

def video_tools_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

def download_video(root: Path, item: Asset, browser: str | None = None,
                   on_progress=lambda detail: None) -> tuple[Path, str]:
    if not _video_source(item.url, item.platform):
        raise EngineError("Unsupported video source.")
    if not video_tools_available():
        raise EngineError("Install FFmpeg and FFprobe to download best-quality video and audio.")
    stage = root / "archive" / "v3-partials" / item.token
    stage.mkdir(parents=True, exist_ok=True)
    # A completed but unarchived file is reused by yt-dlp; .part files resume if supported.
    command = ytdlp_base(browser) + [
        "--no-simulate", "--continue", "--no-overwrites", "--progress", "--newline",
        "--progress-template", "download:V3PROGRESS %(progress._percent_str)s %(progress._speed_str)s %(progress._eta_str)s",
        "--format", "bestvideo*+bestaudio/best", "--output", str(stage / "media.%(ext)s"),
        "--print", "after_move:filepath", "--", item.url,
    ]
    files = []
    rate_limited = False
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    try:
        for line in process.stdout:
            line = line.strip()
            if line.startswith("V3PROGRESS "):
                detail = re.sub(r"\x1b\[[0-9;]*m", "", line[len("V3PROGRESS "):])
                on_progress("Video " + detail[:70])
                continue
            low = line.lower()
            if "429" in low or "too many requests" in low or "rate limit" in low:
                rate_limited = True
            try:
                p = Path(line).resolve()
                if p.is_relative_to(stage.resolve()) and p.is_file() and p.suffix.lower().lstrip(".") in VIDEOS:
                    files.append(p)
            except (OSError, ValueError):
                pass
        code = process.wait()
    except BaseException:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise
    finally:
        process.stdout.close()
    if rate_limited:
        raise RateLimited("Video rate limit reached; retry later.")
    if code:
        raise EngineError(f"Video engine failed (exit code {code}).")
    # yt-dlp might skip an already complete file on retry; only accept a single final output.
    if not files:
        files = [p for p in stage.glob("media.*") if p.is_file()
                 and p.suffix.lower().lstrip(".") in VIDEOS and p.stem == "media"]
    files = list(dict.fromkeys(files))
    if len(files) != 1:
        raise EngineError("Video engine did not produce exactly one completed media file.")
    file = files[0]
    try:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(file)],
                               capture_output=True, text=True, timeout=30, check=True)
        streams = json.loads(probe.stdout)["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video")
        width, height = int(video["width"]), int(video["height"])
        if width <= 0 or height <= 0 or file.stat().st_size <= 0:
            raise ValueError("invalid video")
    except (subprocess.SubprocessError, ValueError, KeyError, StopIteration, OSError) as exc:
        # Do not retain a corrupt final file as a successful/resumable result.
        file.unlink(missing_ok=True)
        raise EngineError("Video verification failed.") from exc
    target = destination(root, item, file.suffix.lower().lstrip("."))
    target.parent.mkdir(parents=True, exist_ok=True)
    file.replace(target)
    shutil.rmtree(stage, ignore_errors=True)
    audio = "audio" if any(s.get("codec_type") == "audio" for s in streams) else "no audio stream"
    return target, f"{width}x{height}, {audio}"
