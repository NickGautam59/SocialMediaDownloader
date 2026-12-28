"""Yield eligible native media as gallery-dl discovers it, without pre-counting."""
from __future__ import annotations

import json
import subprocess
import tempfile
from datetime import date, timedelta
from urllib.parse import urlsplit

from .core import RangeSpec, platform_for
from .engines import (EngineError, RateLimited, _direct_facebook_video,
                      gallery_command, parse_gallery, scan_video)

def stream_command(platform: str, url: str, browser: str | None = None,
                   date_after: str | None = None) -> list[str]:
    # Works with both Alpha1 and Alpha1 + previous fast-date patch.
    command = gallery_command(platform, url, browser)
    command[2] = "v3.direct_worker"
    index = command.index("--")
    flags = ["-o", "output.jsonl=true"]
    if date_after:
        flags += ["--date-after", date_after]
    command[index:index] = flags
    return command

def iter_records(command):
    """Read stdout incrementally; stderr is captured privately, not piped."""
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=errors,
            encoding="utf-8", errors="replace", bufsize=1
        )
        try:
            for line in process.stdout:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError as exc:
                    raise EngineError("Invalid extractor stream; check installed gallery-dl version.") from exc
                if isinstance(entry, list) and entry and entry[0] == -1:
                    raise EngineError("Extractor reported an error. The current download may be incomplete.")
                yield entry
            status = process.wait()
            errors.seek(0)
            stderr = errors.read().decode("utf-8", errors="replace").lower()
            if "429" in stderr or "too many requests" in stderr or "rate limit" in stderr:
                raise RateLimited("Platform rate limit reached. Wait before trying again.")
            if status or "[error]" in stderr or "error:" in stderr:
                if "403" in stderr or "401" in stderr or "login" in stderr:
                    raise EngineError("Platform denied access or requires authentication.")
                raise EngineError("Extractor reported an error. The current download may be incomplete.")
        finally:
            # Ctrl+C, latest-N limit, or a download error must stop extraction.
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if process.stdout is not None:
                process.stdout.close()

def eligible_items(items, kind: str, period: RangeSpec):
    """Preserve order and unique items; latest N uses extractor discovery order."""
    seen = set()
    selected_posts = set()
    try:
        for item in items:
            if kind != "all" and item.kind != kind:
                continue
            if period.start or period.end:
                if item.day is None:
                    continue
                if period.start and item.day < period.start:
                    continue
                if period.end and item.day > period.end:
                    continue
            if item.key in seen:
                continue
            seen.add(item.key)
            if period.latest and item.post_id not in selected_posts:
                if len(selected_posts) >= period.latest:
                    # Finish contiguous media from the Nth matching post.
                    break
                selected_posts.add(item.post_id)
            yield item
    finally:
        close = getattr(items, "close", None)
        if close:
            close()

def raw_items(platform, url, browser, date_after):
    if platform_for(url) != platform:
        raise ValueError("Platform and URL do not match.")
    if (platform == "facebook" and _direct_facebook_video(url)) or urlsplit(url).hostname == "v.redd.it":
        # A single video still needs its ID/metadata for archive and format selection.
        yield from scan_video(platform, url, browser).items
        return
    records = iter_records(stream_command(platform, url, browser, date_after))
    try:
        for entry in records:
            result = parse_gallery(platform, [entry])
            yield from result.items
    finally:
        records.close()

def stream_assets(platform: str, url: str, kind: str, period: RangeSpec,
                  browser: str | None = None, fast_dates: bool = True):
    cutoff = None
    if platform == "facebook" and fast_dates and period.start and period.start > date.min:
        cutoff = (period.start - timedelta(days=1)).isoformat()
    return eligible_items(raw_items(platform, url, browser, cutoff), kind, period)
