"""Data models, path resolution, and formatting utilities for RedBeat."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


def get_music_root() -> Path:
    """Return %USERPROFILE%\\Desktop\\RedBeat_Music\\ (or ~/Desktop/RedBeat_Music on macOS/Linux)."""
    userprofile = os.environ.get("USERPROFILE")
    base = Path(userprofile) if userprofile else Path.home()
    desktop = base / "Desktop"
    if desktop.is_dir() or os.name == "nt":
        return desktop / "RedBeat_Music"
    music_dir = base / "Music"
    return (music_dir if music_dir.is_dir() else base) / "RedBeat_Music"


def get_app_data_dir() -> Path:
    """Return %USERPROFILE%\\.redbeat\\ (or ~/.redbeat)."""
    userprofile = os.environ.get("USERPROFILE")
    base = Path(userprofile) if userprofile else Path.home()
    return base / ".redbeat"


def sanitize_filename(name: str, fallback: str = "Unknown") -> str:
    """Sanitize a string for safe use as a Windows file or folder name."""
    if not name:
        return fallback
    # Replace forbidden Windows filename characters with space or dash
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    # Collapse whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # Windows does not allow trailing dots or spaces
    cleaned = cleaned.rstrip(". ")
    if not cleaned:
        return fallback
    # Avoid reserved Windows device names
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if cleaned.upper() in reserved:
        cleaned = f"_{cleaned}"
    return cleaned[:140]


def format_duration(seconds: Optional[float]) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(seconds)
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def infer_genre_name(
    raw_genre: Optional[str],
    tags: Optional[list[str]] = None,
    categories: Optional[list[str]] = None,
    title: str = "",
    artist: str = "",
    album: str = "",
    playlist_tag: str = "",
    description: str = "",
) -> str:
    """Normalize or auto-infer a clean genre/category name, falling back to Uncategorized."""
    candidates: list[str] = []
    if raw_genre:
        candidates.append(raw_genre)
    if categories:
        candidates.extend(categories)

    keyword_rules: list[tuple[tuple[str, ...], str]] = [
        (("lo-fi", "lofi", "chillhop", "chill beats"), "Lo-Fi"),
        (("phonk", "drift phonk"), "Phonk"),
        (("synthwave", "retrowave", "vaporwave", "cyberpunk"), "Synthwave"),
        (("nocopyrightsounds", "ncs", "dubstep", "future bass", "drum & bass", "drum and bass", "dnb", "edm", "electronic", "techno", "trance", "house", "electro"), "Electronic"),
        (("hip-hop", "hip hop", "hiphop", "rap", "trap", "drill", "freestyle"), "Hip-Hop"),
        (("bollywood", "hindi", "punjabi", "desi", "filmi", "bhangra", "t-series", "coke studio"), "Bollywood & Desi"),
        (("indian classical", "carnatic", "hindustani", "sitar", "tabla", "raga"), "Indian Classical"),
        (("classical", "orchestra", "symphony", "piano solo", "violin", "beethoven", "mozart"), "Classical"),
        (("metal", "heavy metal", "deathcore", "metalcore", "hard rock"), "Metal"),
        (("rock", "punk", "grunge", "alternative rock", "alt rock"), "Rock"),
        (("r&b", "rnb", "soul", "neo soul"), "R&B"),
        (("jazz", "blues", "saxophone", "bossa nova"), "Jazz"),
        (("k-pop", "kpop", "bts", "blackpink"), "K-Pop"),
        (("j-pop", "jpop", "anime", "ost"), "J-Pop & OST"),
        (("workout", "gym", "running", "cardio", "fitness", "motivation"), "Workout"),
        (("ambient", "meditation", "sleep", "study", "focus", "rain", "relaxing"), "Ambient"),
        (("chill", "vibes", "acoustic", "unplugged"), "Chill & Acoustic"),
        (("indie", "folk", "country", "americana"), "Indie & Folk"),
        (("latin", "reggaeton", "salsa", "bachata"), "Latin"),
        (("reggae", "dancehall", "afrobeats", "afrobeat"), "Afrobeats & Reggae"),
        (("soundtrack", "score", "cinematic", "movie", "trailer"), "Soundtrack"),
        (("instrumental", "karaoke", "backing track"), "Instrumental"),
        (("pop", "hits", "top 40", "dance pop"), "Pop"),
    ]

    if tags:
        known_tags = {kw: label for kws, label in keyword_rules for kw in kws}
        for tag in tags:
            low = tag.strip().lower()
            if low in known_tags:
                candidates.append(known_tags[low])
                break

    for cand in candidates:
        val = cand.strip()
        if not val:
            continue
        low = val.lower()
        if low in {"music", "entertainment", "people & blogs", "film & animation", "uncategorized"}:
            continue
        for kws, canonical in keyword_rules:
            if low in kws or any(k == low for k in kws):
                return canonical
        return sanitize_filename(val.title() if val.islower() else val, "Uncategorized")

    # Auto-categorize from title, artist, album, playlist_tag, description, and tags text
    combined = " ".join(
        part for part in (title, artist, album, playlist_tag, description, " ".join(tags or [])) if part
    ).lower()
    if combined:
        for kws, canonical in keyword_rules:
            for kw in kws:
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", combined):
                    return canonical

    return "Uncategorized"


@dataclass
class Track:
    """Unified representation of a streaming or local MP3 track."""

    video_id: str = ""
    title: str = "Unknown Title"
    artist: str = "Unknown Artist"
    album: str = ""
    genre: str = "Uncategorized"
    duration: float = 0.0
    release_year: str = ""
    track_number: str = ""
    thumbnail_url: str = ""
    webpage_url: str = ""
    local_path: Optional[str] = None
    playlist_tag: str = ""
    bitrate_kbps: int = 0
    file_size_bytes: int = 0
    source_kind: str = "stream"  # "stream" | "local"
    item_type: str = "track"     # "track" | "playlist" | "album"
    playlist_id: str = ""
    source_playlist_id: str = ""
    track_count: int = 0
    track_index: int = 0         # Sequential 1-based local library number (#1, #2, ...)
    downloaded_at: str = ""      # Download date/time string (YYYY-MM-DD HH:MM)
    waveform_sig: str = ""       # Cached sound wave fingerprint JSON

    @property
    def is_local(self) -> bool:
        return bool(self.local_path and Path(self.local_path).is_file())

    @property
    def display_icon(self) -> str:
        if self.item_type == "playlist":
            return "📁"
        if self.item_type == "album":
            return "💿"
        return "🎵"

    @property
    def number_str(self) -> str:
        return f"#{self.track_index}" if self.track_index > 0 else "—"

    @property
    def downloaded_date_short(self) -> str:
        if not self.downloaded_at:
            return "—"
        return self.downloaded_at[:10]

    @property
    def status_badge(self) -> str:
        if self.item_type in ("playlist", "album"):
            count_txt = f"{self.track_count} tracks" if self.track_count else "Playlist"
            return f"[📁 {count_txt}]"
        if self.is_local:
            return f"[✓ MP3 #{self.track_index}]" if self.track_index > 0 else "[✓ MP3]"
        return "[☁ STREAM]"

    @property
    def duration_str(self) -> str:
        return format_duration(self.duration) if self.duration > 0 else "--:--"


@dataclass
class PlaylistInfo:
    """Represents a YouTube / YouTube Music playlist, album, or mood category."""

    playlist_id: str
    title: str
    subtitle: str = ""
    thumbnail_url: str = ""
    track_count: int = 0
    kind: str = "playlist"  # "playlist" | "mood" | "genre" | "local_genre"
    params: str = ""


@dataclass
class DownloadProgress:
    """Live progress payload emitted by Downloader."""

    track_id: str
    title: str
    artist: str
    percent: float = 0.0
    speed_mb_s: float = 0.0
    eta_seconds: Optional[int] = None
    stage: str = "Queued"
    done: bool = False
    error: Optional[str] = None
    output_path: Optional[str] = None
    genre: str = "Uncategorized"


@dataclass
class AuthState:
    """Represents current authentication state (Guest vs Logged-in)."""

    mode: str = "guest"  # "guest" | "cookies" | "ytmusic_headers" | "ytmusic_oauth"
    browser: str = ""
    account_name: str = ""
    headers_path: str = ""
    cookies_path: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def is_authenticated(self) -> bool:
        return self.mode != "guest"

    @property
    def badge_text(self) -> str:
        if not self.is_authenticated:
            return "[GUEST MODE]"
        label = self.account_name or self.browser.title() or "YouTube Account"
        return f"[LOGGED IN: {label}]"
