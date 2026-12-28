"""Platform-independent media selection and persistent download archive."""
from __future__ import annotations

import calendar
import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
IMAGES = {"jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "tiff"}
VIDEOS = {"mp4", "webm", "mov", "mkv", "m4v"}

def host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)

def platform_for(url: str) -> str:
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Use a normal HTTPS Facebook or Reddit link.")
    if host_matches(host, "facebook.com") or host == "fb.watch":
        return "facebook"
    if host_matches(host, "reddit.com") or host in {"redd.it", "i.redd.it", "v.redd.it", "preview.redd.it"}:
        return "reddit"
    raise ValueError("V3 supports Facebook and Reddit only.")

def normalize_url(value: str) -> tuple[str, str]:
    from urllib.parse import parse_qsl, urlencode, urlunsplit
    url = value.strip()
    if "://" not in url:
        url = "https://" + url
    platform = platform_for(url)
    p = urlsplit(url)
    params = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
              if k.lower() not in {"fbclid", "igsh", "ref", "ref_src", "share_id"}
              and not k.lower().startswith("utm_")]
    path = p.path or "/"
    host = p.netloc
    # Use chronological Reddit listings, not the default hot sort.
    if platform == "reddit" and host_matches(p.hostname or "", "reddit.com"):
        m = re.fullmatch(r"/r/([A-Za-z0-9_]+)(?:/(?:hot|new|top|rising|controversial))?/?", path)
        u = re.fullmatch(r"/(?:u|user)/([A-Za-z0-9_-]+)(?:/(?:submitted|overview))?/?", path)
        if m:
            host, path, params = "www.reddit.com", f"/r/{m[1]}/new/", []
        elif u:
            host, path, params = "www.reddit.com", f"/user/{u[1]}/submitted/", [("sort", "new")]
    return platform, urlunsplit(("https", host, path, urlencode(params), ""))

def safe_name(value: str, limit: int = 64) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value)).strip(" .")
    if not name or name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",
        *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}:
        name = "_" + name
    return name[:limit].rstrip(" .") or "Unknown"

def parse_date(value) -> date | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, timezone.utc).date()
        s = str(value).strip()
        if re.fullmatch(r"\d{8}", s):
            return datetime.strptime(s, "%Y%m%d").date()
        if re.fullmatch(r"\d{9,12}", s):
            return datetime.fromtimestamp(int(s), timezone.utc).date()
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (dt.astimezone(timezone.utc) if dt.tzinfo else dt).date()
    except (ValueError, OSError, OverflowError):
        return None

def months_ago(today: date, months: int) -> date:
    y, m = divmod(today.year * 12 + today.month - 1 - months, 12)
    return date(y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1]))

@dataclass(frozen=True)
class RangeSpec:
    label: str
    start: date | None = None
    end: date | None = None
    latest: int | None = None

def range_preset(choice: str, today: date | None = None) -> RangeSpec:
    today = today or datetime.now(timezone.utc).date()
    if choice == "1":
        return RangeSpec("New media only (all accessible history)")
    if choice == "2":
        return RangeSpec("Last 7 days", today - timedelta(days=6), today)
    if choice in {"3","4","5","6"}:
        months = {"3":1,"4":3,"5":6,"6":12}[choice]
        return RangeSpec(f"Last {months} month(s)", months_ago(today, months), today)
    if choice == "7":
        return RangeSpec("All accessible media")
    raise ValueError("Unknown range option.")

@dataclass(frozen=True)
class Asset:
    key: str
    platform: str
    post_id: str
    kind: str
    url: str
    day: date | None
    owner: str
    extension: str = ""
    legacy_id: str = ""

    @property
    def token(self) -> str:
        return hashlib.sha256(self.key.encode("utf-8")).hexdigest()[:24]

def select_assets(items: list[Asset], kind: str, period: RangeSpec) -> tuple[list[Asset], int]:
    """Latest N means posts, not individual carousel images; archive filtering comes later."""
    filtered = []
    unknown = 0
    for item in items:
        if kind != "all" and item.kind != kind:
            continue
        if period.start or period.end:
            if item.day is None:
                unknown += 1
                continue
            if period.start and item.day < period.start:
                continue
            if period.end and item.day > period.end:
                continue
        filtered.append(item)
    if period.latest:
        # Preserve extractor order on ties; dates are UTC calendar days.
        ordered = sorted(filtered, key=lambda item: item.day or date.min, reverse=True)
        posts = list(dict.fromkeys(item.post_id for item in ordered))[:period.latest]
        selected = set(posts)
        filtered = [item for item in ordered if item.post_id in selected]
    unique = {}
    for item in filtered:
        unique.setdefault(item.key, item)
    return list(unique.values()), unknown

class Archive:
    """Separate V3 database; old gallery-dl archive is never modified."""
    def __init__(self, root: Path = ROOT):
        self.root = root.resolve()
        directory = self.root / "archive"
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "v3.sqlite3", timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS completed (
            media_key TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL,
            finished_utc TEXT NOT NULL, quality TEXT NOT NULL DEFAULT '')""")
        if "quality" not in {row[1] for row in self.db.execute("PRAGMA table_info(completed)")}:
            self.db.execute("ALTER TABLE completed ADD COLUMN quality TEXT NOT NULL DEFAULT ''")
        self.db.commit()
        self.legacy_entries: set[str] = set()
        self.legacy_files: dict[str, Path] = {}
        self._load_legacy()

    def _load_legacy(self):
        old = self.root / "archive" / "downloads.sqlite3"
        if old.is_file():
            try:
                with closing(sqlite3.connect(old.as_uri() + "?mode=ro", uri=True)) as db:
                    self.legacy_entries = {row[0] for row in db.execute("SELECT entry FROM archive")}
            except sqlite3.Error:
                pass
        for base in (self.root/"downloads"/"facebook", self.root/"gallery-dl"/"facebook"):
            if base.is_dir():
                for path in base.rglob("*"):
                    if path.is_file() and path.suffix.lower().lstrip(".") in IMAGES:
                        self.legacy_files.setdefault(path.name.lower(), path)

    def known(self, item: Asset) -> bool:
        row = self.db.execute("SELECT path, size FROM completed WHERE media_key=?", (item.key,)).fetchone()
        if row:
            try:
                path = (self.root / row[0]).resolve()
                if path.is_relative_to(self.root) and path.is_file() and path.stat().st_size == row[1] > 0:
                    return True
            except OSError:
                pass
        # Recognize default old Facebook media-ID filenames, even if V1
        # used download.bat without the SQLite archive. Verify the actual file.
        if item.platform == "facebook" and item.kind == "image" and item.legacy_id:
            for ext in IMAGES:
                filename = f"{item.legacy_id}.{ext}"
                p = self.legacy_files.get(filename.lower())
                if p:
                    try:
                        from PIL import Image
                        with Image.open(p) as image:
                            image.verify()
                        return True
                    except (OSError, ValueError, SyntaxError):
                        pass
        return False

    def record(self, item: Asset, path: Path, quality: str = ""):
        path = path.resolve()
        size = path.stat().st_size
        if size <= 0 or not path.is_relative_to(self.root):
            raise ValueError("Cannot archive an empty file or external path.")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO completed (media_key,path,size,finished_utc,quality) VALUES (?, ?, ?, ?, ?)",
                (item.key, str(path.relative_to(self.root)), size, datetime.now(timezone.utc).isoformat(), quality))

    def close(self):
        self.db.close()

def destination(root: Path, item: Asset, extension: str) -> Path:
    day = item.day.isoformat() if item.day else "undated"
    folder = "Images" if item.kind == "image" else "Videos"
    return root / "downloads" / "V3" / item.platform / safe_name(item.owner) / folder / (
        f"{day}_{safe_name(item.post_id, 28)}_{item.token}.{extension}")
