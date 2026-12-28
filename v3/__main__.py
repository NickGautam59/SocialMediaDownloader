"""Interactive V3 entry point. Run from the repository root: python -m v3."""
from __future__ import annotations

import os
import shutil
import sys
import time
import unicodedata
from datetime import date
from pathlib import Path

from . import __version__
from .core import Archive, ROOT, RangeSpec, normalize_url, range_preset
from .engines import EngineError, RateLimited, download_image, download_video, video_tools_available
from .direct import stream_assets

# Presentation helpers: standard library only, with a fallback for older
# Windows terminals and restricted output encodings.
def symbol(value: str, fallback: str = "") -> str:
    try:
        value.encode(sys.stdout.encoding or "utf-8", errors="strict")
        return value
    except (UnicodeError, LookupError):
        return fallback


def display_width(value: str) -> int:
    width = 0
    for char in value:
        if unicodedata.combining(char) or unicodedata.category(char) in {"Mn", "Me", "Cf"}:
            continue
        width += 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
    return width


def fit(value: str, limit: int) -> str:
    if display_width(value) <= limit:
        return value
    if limit <= 0:
        return ""
    suffix = symbol("…", ".")
    result = ""
    for char in value:
        if display_width(result + char + suffix) > limit:
            break
        result += char
    return result + suffix


def rule(character: str = "─") -> str:
    width = min(64, max(20, shutil.get_terminal_size((80, 24)).columns - 1))
    return symbol(character, "-") * width


def section(title: str, icon: str = "") -> None:
    print()
    print(rule())
    print(f"  {symbol(icon)}  {title}" if symbol(icon) else f"  {title}")
    print(rule())


def menu_option(number: str, icon: str, label: str) -> None:
    prefix = symbol(icon)
    print(f"  [{number}]  {prefix}  {label}" if prefix else f"  [{number}]  {label}")


def message(icon: str, text: str, fallback: str = "") -> None:
    prefix = symbol(icon, fallback)
    print(f"  {prefix}  {text}" if prefix else f"  {text}")


def ask(prompt: str) -> str:
    return input(f"\n  {symbol('❯', '>')} {prompt}")


def choose(prompt: str, options: set[str], default: str) -> str:
    while True:
        reply = ask(prompt).strip() or default
        if reply in options:
            return reply
        message("⚠️", "Invalid option. Try again.", "Warning:")

def confirm(prompt: str) -> bool:
    return ask(prompt + " [y/N]: ").strip().lower() in {"y", "yes"}

def choose_range() -> RangeSpec:
    section("DOWNLOAD RANGE  |  UTC", "📅")
    menu_option("1", "🔄", "Only new media")
    print()
    menu_option("2", "📆", "Last 7 days")
    menu_option("3", "📆", "Last 1 month")
    menu_option("4", "📆", "Last 3 months")
    menu_option("5", "📆", "Last 6 months")
    menu_option("6", "📆", "Last 1 year")
    print()
    menu_option("7", "📚", "Everything accessible")
    menu_option("8", "🗓️", "Custom date range")
    menu_option("9", "🔢", "Latest N matching posts")
    option = choose("Choose [4]: ", set("123456789"), "4")
    if option == "8":
        while True:
            try:
                start = date.fromisoformat(ask("From (YYYY-MM-DD): ").strip())
                end = date.fromisoformat(ask("To   (YYYY-MM-DD): ").strip())
                if end < start:
                    raise ValueError
                return RangeSpec(f"{start} to {end}", start, end)
            except ValueError:
                message("⚠️", "Enter valid dates; end must be on or after start.", "Warning:")
    if option == "9":
        while True:
            try:
                n = int(ask("Number of posts: "))
                if n < 1:
                    raise ValueError
                return RangeSpec(f"Latest {n} matching posts", latest=n)
            except ValueError:
                message("⚠️", "Enter a positive whole number.", "Warning:")
    return range_preset(option)

def choose_browser() -> str | None:
    section("BROWSER SESSION", "🔐")
    menu_option("0", "🌐", "Public access / no login (default)")
    print()
    menu_option("1", "🌐", "Google Chrome")
    menu_option("2", "🌐", "Microsoft Edge")
    menu_option("3", "🦁", "Brave")
    menu_option("4", "🦊", "Firefox")
    answer = choose("Choose [0]: ", set("01234"), "0")
    browser = {"0":None, "1":"chrome", "2":"edge", "3":"brave", "4":"firefox"}[answer]
    if browser:
        message("🔐", "The selected engine will read your existing local browser session.")
        message("ℹ️", "Use only your own session and content you are authorized to download.")
        if not confirm("Allow this session for this run?"):
            return None
    return browser

def size_label(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return ""

def duration_label(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}h {minutes:02}m {seconds:02}s" if hours else f"{minutes}m {seconds:02}s"

class Progress:
    def __init__(self, total: int | None):
        self.total = total
        self.discovered = 0
        self.ok = self.failed = self.skipped = 0
        self.bytes = 0
        self.transferred = 0
        self.started = time.monotonic()
        self.last_update = 0.0
        self.width = 0
        self.detail = ""

    @property
    def processed(self):
        return self.ok + self.failed + self.skipped

    def draw(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_update < .3:
            return
        if not force and not sys.stdout.isatty():
            return
        self.last_update = now
        elapsed = max(now - self.started, .001)
        done = self.processed
        speed = size_label(self.transferred / elapsed) + "/s"
        terminal_width = max(20, shutil.get_terminal_size((100, 24)).columns - 1)
        saved = symbol("✅", "OK")
        skipped = symbol("⏭️", "Skip")
        failed = symbol("❌", "Fail")
        seen = symbol("🔎", "Found")
        elapsed_label = duration_label(elapsed)
        if self.total is None:
            line = (f"{seen} {self.discovered} | Done {done} | {saved} {self.ok} "
                    f"| {skipped} {self.skipped} | {failed} {self.failed} "
                    f"| {symbol('⚡', 'Avg')} {speed} | {symbol('⏱️', 'Time')} {elapsed_label}")
            compact = (f"Found {self.discovered} | OK {self.ok} | Skip {self.skipped} "
                       f"| Fail {self.failed} | {speed} | {elapsed_label}")
        else:
            fraction = done / self.total if self.total else 1
            fill = min(20, max(0, int(fraction * 20)))
            eta = duration_label(elapsed / done * (self.total - done)) if done else "--"
            bar = symbol("█", "#") * fill + symbol("░", "-") * (20-fill)
            line = (f"[{bar}] {fraction:5.1%} {done}/{self.total} | Left {self.total-done} "
                    f"| {saved} {self.ok} | {skipped} {self.skipped} | {failed} {self.failed} "
                    f"| {speed} | ETA {eta}")
            compact = (f"{done}/{self.total} | Left {self.total-done} | OK {self.ok} "
                       f"| Skip {self.skipped} | Fail {self.failed} | ETA {eta}")
        if display_width(line) > terminal_width:
            line = compact
        if self.detail:
            line += " | " + self.detail
        if sys.stdout.isatty():
            line = fit(line, terminal_width)
            padding = " " * max(0, self.width - display_width(line))
            sys.stdout.write("\r" + line + padding)
            sys.stdout.flush()
            self.width = display_width(line)
        else:
            print("  " + line)

    def on_bytes(self, n: int):
        self.transferred += n
        self.draw()

    def video_progress(self, detail: str):
        self.detail = detail
        self.draw()

    def finish(self):
        self.draw(force=True)
        if sys.stdout.isatty():
            print()

def run_downloads(archive: Archive, items, browser):
    from collections.abc import Sized
    progress = Progress(len(items) if isinstance(items, Sized) else None)
    failed = []
    stopped = False
    stop_message = ""
    video_ready = video_tools_available()
    progress.draw(force=True)
    iterator = iter(items)
    try:
        for item in iterator:
            progress.discovered += 1
            progress.detail = ""
            try:
                if archive.known(item):
                    progress.skipped += 1
                    continue
                if item.kind == "image":
                    path, quality = download_image(archive.root, item, progress.on_bytes)
                else:
                    if not video_ready:
                        raise EngineError("FFmpeg/FFprobe not installed; video skipped as failed.")
                    progress.detail = "Video downloading"
                    progress.draw(force=True)
                    path, quality = download_video(archive.root, item, browser, progress.video_progress)
                    progress.transferred += path.stat().st_size
                archive.record(item, path, quality)
                progress.ok += 1
                progress.bytes += path.stat().st_size
                progress.detail = "Saved " + quality
            except RateLimited:
                raise
            except (EngineError, OSError, ValueError) as exc:
                progress.failed += 1
                failed.append((item, str(exc)))
            finally:
                progress.draw(force=True)
                progress.detail = ""
    except KeyboardInterrupt:
        stopped = True
        stop_message = "Interrupted. Unfinished media will not be marked complete."
    except (EngineError, OSError, ValueError) as exc:
        stopped = True
        stop_message = str(exc)
    finally:
        close = getattr(iterator, "close", None)
        if close:
            close()
    progress.finish()
    section("DOWNLOAD SUMMARY", "📊")
    if progress.total is None:
        message("🔎", f"Discovered     : {progress.discovered}", "Found")
    else:
        message("📋", f"Planned        : {progress.total}", "Total")
    message("✅", f"Downloaded     : {progress.ok}", "OK")
    message("⏭️", f"Skipped        : {progress.skipped}", "Skip")
    message("❌", f"Failed         : {progress.failed}", "Fail")
    if progress.total is not None:
        message("📌", f"Unprocessed    : {progress.total-progress.processed}")
    elif progress.discovered != progress.processed:
        message("📌", f"Unfinished     : {progress.discovered-progress.processed}")
    print()
    message("💾", f"Saved size     : {size_label(progress.bytes)}")
    message("⏱️", f"Elapsed        : {duration_label(time.monotonic()-progress.started)}")
    print(rule())
    message("📁", f"Folder: {archive.root / 'downloads' / 'V3'}")
    if stop_message:
        message("⚠️", "STOPPED: " + stop_message, "Warning:")
    elif progress.discovered == 0:
        message("ℹ️", "No matching supported media found.")
    if failed:
        print()
        message("❌", "Failed items", "Errors:")
    for item, reason in failed[:10]:
        print(f"    - {item.post_id[:50]}: {reason}")
    if len(failed) > 10:
        print(f"    ... and {len(failed)-10} more failed items")
    print(rule())
    return [item for item, _ in failed], stopped

def is_single(platform, url):
    from urllib.parse import urlsplit
    p = urlsplit(url)
    if platform == "facebook":
        return p.hostname == "fb.watch" or any(s in p.path for s in
            ("/reel/", "/reels/", "/videos/", "/photo/", "/photo.php", "/posts/", "/share/")) or p.path.rstrip("/") in {"/watch", "/photo"}
    return p.hostname in {"redd.it","i.redd.it","v.redd.it","preview.redd.it"} or "/comments/" in p.path or "/gallery/" in p.path

def workflow(archive: Archive):
    section("NEW DOWNLOAD", "⬇️")
    value = ask("Paste Facebook or Reddit link (Enter to go back): ").strip()
    if not value:
        return
    platform, url = normalize_url(value)
    message("✅", f"Detected: {platform.title()}", "OK")
    section("MEDIA TYPE", "🎞️")
    menu_option("1", "📦", "All supported media")
    menu_option("2", "🖼️", "Images only")
    menu_option("3", "🎬", "Videos / reels only")
    content = {"1":"all", "2":"image", "3":"video"}[choose("Choose [1]: ", {"1","2","3"}, "1")]
    single = is_single(platform, url)
    if platform == "facebook" and not single:
        message("ℹ️", "Facebook profiles primarily expose photos. Use direct video/reel links for videos.")
    browser = choose_browser()
    if content == "video" and not video_tools_available():
        message("⚠️", "FFmpeg and FFprobe are needed for video downloads.", "Warning:")
        return
    if content == "all" and not video_tools_available():
        message("⚠️", "FFmpeg/FFprobe unavailable; downloading images only.", "Warning:")
        content = "image"
    fast_dates = True
    if platform == "facebook" and not single:
        section("FACEBOOK DATE MODE", "⚡")
        menu_option("1", "⚡", "Fast date cutoff (may miss out-of-order photos)")
        menu_option("2", "📚", "Complete history discovery (slower)")
        fast_dates = choose("Choose [1]: ", {"1","2"}, "1") == "1"
    period = RangeSpec("Single link") if single else choose_range()
    if period.latest:
        message("ℹ️", "Latest N uses the order in which the platform exposes posts.")
    if platform == "facebook" and period.start and fast_dates:
        message("⚡", "Fast date cutoff enabled. Out-of-order media may be missed.")
    section("DOWNLOAD IN PROGRESS", "⬇️")
    message("📅", f"Range: {period.label}")
    message("💎", "Highest available quality")
    message("⚡", "Direct mode: download as media is discovered")
    print()
    items = stream_assets(platform, url, content, period, browser, fast_dates)
    failed, stopped = run_downloads(archive, items, browser)
    if failed and not stopped and confirm(f"Retry {len(failed)} failed file(s) once?"):
        run_downloads(archive, failed, browser)
    if os.name == "nt" and (archive.root / "downloads" / "V3").is_dir() and confirm("Open download folder?"):
        os.startfile(str(archive.root / "downloads" / "V3"))

def main():
    print("\n" + rule("═"))
    message("⬇️", "SOCIAL MEDIA DOWNLOADER", "")
    print(f"  V{__version__}  |  Facebook + Reddit")
    message("💎", "Highest available quality")
    print(rule("═"))
    message("ℹ️", "Download only content you own or have permission to download.")
    archive = Archive(ROOT)
    try:
        while True:
            section("MAIN MENU", "🏠")
            menu_option("1", "⬇️", "Download media")
            menu_option("2", "📂", "Open download folder")
            menu_option("3", "🚪", "Exit")
            choice = choose("Choose [1]: ", {"1","2","3"}, "1")
            if choice == "3":
                break
            if choice == "2":
                folder = ROOT / "downloads" / "V3"
                folder.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(folder))
                else:
                    print(folder)
                continue
            try:
                workflow(archive)
            except (EngineError, ValueError, OSError) as exc:
                message("❌", f"ERROR: {exc}", "Error:")
            except KeyboardInterrupt:
                message("⚠️", "Cancelled.", "Cancelled:")
            except EOFError:
                break
    except (KeyboardInterrupt, EOFError):
        message("👋", "Goodbye.")
    finally:
        archive.close()

if __name__ == "__main__":
    main()
