"""Local Desktop music library scanner, SQLite index, config persistence, and safe file deletion."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Optional

from mutagen.id3 import ID3
from mutagen.mp3 import MP3

from core.models import AuthState, Track, get_app_data_dir, get_music_root


class LocalLibrary:
    """Manages local MP3 indexing in SQLite and app config in %USERPROFILE%\\.redbeat\\."""

    def __init__(self, music_root: Optional[Path] = None, app_data_dir: Optional[Path] = None) -> None:
        self.music_root = music_root or get_music_root()
        self.app_data_dir = app_data_dir or get_app_data_dir()
        self.music_root.mkdir(parents=True, exist_ok=True)
        self.app_data_dir.mkdir(parents=True, exist_ok=True)

        self.db_path = self.app_data_dir / "library.db"
        self.config_path = self.app_data_dir / "config.json"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    local_path TEXT PRIMARY KEY,
                    video_id TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    album TEXT DEFAULT '',
                    genre TEXT DEFAULT 'Uncategorized',
                    duration REAL DEFAULT 0.0,
                    release_year TEXT DEFAULT '',
                    track_number TEXT DEFAULT '',
                    bitrate_kbps INTEGER DEFAULT 0,
                    file_size_bytes INTEGER DEFAULT 0,
                    webpage_url TEXT DEFAULT '',
                    playlist_tag TEXT DEFAULT '',
                    thumbnail_url TEXT DEFAULT '',
                    mtime REAL DEFAULT 0.0
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_video_id ON tracks(video_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_genre ON tracks(genre)")

    # ------------------------------------------------------------------
    # Config & Auth persistence
    # ------------------------------------------------------------------
    def load_config(self) -> dict:
        if not self.config_path.is_file():
            return {"volume": 85, "loop_mode": "off", "auth": {"mode": "guest"}}
        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"volume": 85, "loop_mode": "off", "auth": {"mode": "guest"}}

    def save_config(self, config: dict) -> None:
        try:
            with open(self.config_path, "w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def load_auth_state(self) -> AuthState:
        cfg = self.load_config()
        auth_raw = cfg.get("auth") or {}
        return AuthState(
            mode=auth_raw.get("mode", "guest"),
            browser=auth_raw.get("browser", ""),
            account_name=auth_raw.get("account_name", ""),
            headers_path=auth_raw.get("headers_path", ""),
            cookies_path=auth_raw.get("cookies_path", ""),
            extra=auth_raw.get("extra", {}),
        )

    def save_auth_state(self, auth: AuthState) -> None:
        cfg = self.load_config()
        cfg["auth"] = {
            "mode": auth.mode,
            "browser": auth.browser,
            "account_name": auth.account_name,
            "headers_path": auth.headers_path,
            "cookies_path": auth.cookies_path,
            "extra": auth.extra,
        }
        self.save_config(cfg)

    def clear_auth_files(self) -> None:
        for fname in ("headers_auth.json", "oauth.json", "cookies.txt"):
            p = self.app_data_dir / fname
            if p.is_file():
                try:
                    p.unlink()
                except Exception:
                    pass
        self.save_auth_state(AuthState(mode="guest"))

    # ------------------------------------------------------------------
    # Scanning & Indexing
    # ------------------------------------------------------------------
    def _parse_mp3_file(self, path: Path, existing_row: Optional[sqlite3.Row] = None) -> Track:
        """Read ID3 tags and MP3 audio properties from disk."""
        folder_genre = path.parent.name if path.parent != self.music_root else "Uncategorized"
        stem_parts = path.stem.split(" - ", 1)
        fallback_artist = stem_parts[0].strip() if len(stem_parts) == 2 else "Unknown Artist"
        fallback_title = stem_parts[1].strip() if len(stem_parts) == 2 else path.stem

        title = fallback_title
        artist = fallback_artist
        album = ""
        genre = folder_genre or "Uncategorized"
        release_year = ""
        track_number = ""
        duration = 0.0
        bitrate_kbps = 0
        webpage_url = ""
        video_id = ""
        playlist_tag = existing_row["playlist_tag"] if existing_row else ""
        thumbnail_url = existing_row["thumbnail_url"] if existing_row else ""

        try:
            audio = MP3(path)
            if audio.info:
                duration = float(getattr(audio.info, "length", 0.0) or 0.0)
                bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
                bitrate_kbps = bitrate // 1000 if bitrate else 0
            tags = audio.tags
            if tags is not None:
                if "TIT2" in tags and tags["TIT2"].text:
                    title = str(tags["TIT2"].text[0]).strip() or title
                if "TPE1" in tags and tags["TPE1"].text:
                    artist = str(tags["TPE1"].text[0]).strip() or artist
                if "TALB" in tags and tags["TALB"].text:
                    album = str(tags["TALB"].text[0]).strip()
                if "TCON" in tags and tags["TCON"].text:
                    genre = str(tags["TCON"].text[0]).strip() or genre
                if "TDRC" in tags and tags["TDRC"].text:
                    release_year = str(tags["TDRC"].text[0]).strip()
                if "TRCK" in tags and tags["TRCK"].text:
                    track_number = str(tags["TRCK"].text[0]).strip()
                for key in tags.keys():
                    if key.startswith("COMM"):
                        comm_text = " ".join(str(t) for t in getattr(tags[key], "text", []))
                        if "youtube.com" in comm_text or "youtu.be" in comm_text:
                            webpage_url = comm_text.strip()
                            if "v=" in webpage_url:
                                video_id = webpage_url.split("v=", 1)[1].split("&", 1)[0]
                    elif key.startswith("TXXX:REDBEAT_VIDEO_ID") and tags[key].text:
                        video_id = str(tags[key].text[0]).strip()
                    elif key.startswith("TXXX:REDBEAT_PLAYLIST") and tags[key].text:
                        playlist_tag = str(tags[key].text[0]).strip()
        except Exception:
            # Fallback to reading ID3 alone if MP3 frame header fails
            try:
                tags = ID3(path)
                if "TIT2" in tags and tags["TIT2"].text:
                    title = str(tags["TIT2"].text[0]).strip() or title
                if "TPE1" in tags and tags["TPE1"].text:
                    artist = str(tags["TPE1"].text[0]).strip() or artist
            except Exception:
                pass

        if not video_id and existing_row:
            video_id = existing_row["video_id"] or ""
        if not webpage_url and existing_row:
            webpage_url = existing_row["webpage_url"] or ""

        size_bytes = path.stat().st_size if path.is_file() else 0
        return Track(
            video_id=video_id,
            title=title,
            artist=artist,
            album=album,
            genre=genre or "Uncategorized",
            duration=duration,
            release_year=release_year,
            track_number=track_number,
            thumbnail_url=thumbnail_url,
            webpage_url=webpage_url,
            local_path=str(path),
            playlist_tag=playlist_tag,
            bitrate_kbps=bitrate_kbps,
            file_size_bytes=size_bytes,
            source_kind="local",
            item_type="track",
        )

    def scan_library(self) -> list[Track]:
        """Scan %USERPROFILE%\\Desktop\\RedBeat_Music\\ and synchronize SQLite index."""
        self.music_root.mkdir(parents=True, exist_ok=True)
        existing_map: dict[str, sqlite3.Row] = {}
        with self._connect() as conn:
            for row in conn.execute("SELECT * FROM tracks"):
                existing_map[row["local_path"]] = row

        found_paths: set[str] = set()
        tracks: list[Track] = []

        for mp3_path in sorted(self.music_root.rglob("*.mp3")):
            if not mp3_path.is_file():
                continue
            path_str = str(mp3_path)
            found_paths.add(path_str)
            mtime = mp3_path.stat().st_mtime
            row = existing_map.get(path_str)
            if row and abs(float(row["mtime"]) - mtime) < 0.01:
                tracks.append(self._row_to_track(row))
                continue

            track = self._parse_mp3_file(mp3_path, existing_row=row)
            self.upsert_track(track, mtime=mtime)
            tracks.append(track)

        # Remove stale entries no longer on disk
        stale = [p for p in existing_map if p not in found_paths]
        if stale:
            with self._connect() as conn:
                conn.executemany("DELETE FROM tracks WHERE local_path = ?", [(p,) for p in stale])

        tracks.sort(key=lambda t: (t.genre.lower(), t.artist.lower(), t.title.lower()))
        return tracks

    def upsert_track(self, track: Track, mtime: Optional[float] = None) -> None:
        if not track.local_path:
            return
        p = Path(track.local_path)
        if mtime is None and p.is_file():
            mtime = p.stat().st_mtime
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tracks (
                    local_path, video_id, title, artist, album, genre, duration,
                    release_year, track_number, bitrate_kbps, file_size_bytes,
                    webpage_url, playlist_tag, thumbnail_url, mtime
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(local_path) DO UPDATE SET
                    video_id=excluded.video_id,
                    title=excluded.title,
                    artist=excluded.artist,
                    album=excluded.album,
                    genre=excluded.genre,
                    duration=excluded.duration,
                    release_year=excluded.release_year,
                    track_number=excluded.track_number,
                    bitrate_kbps=excluded.bitrate_kbps,
                    file_size_bytes=excluded.file_size_bytes,
                    webpage_url=excluded.webpage_url,
                    playlist_tag=excluded.playlist_tag,
                    thumbnail_url=excluded.thumbnail_url,
                    mtime=excluded.mtime
                """,
                (
                    track.local_path,
                    track.video_id,
                    track.title,
                    track.artist,
                    track.album,
                    track.genre or "Uncategorized",
                    track.duration,
                    track.release_year,
                    track.track_number,
                    track.bitrate_kbps,
                    track.file_size_bytes,
                    track.webpage_url,
                    track.playlist_tag,
                    track.thumbnail_url,
                    mtime or 0.0,
                ),
            )

    def _row_to_track(self, row: sqlite3.Row) -> Track:
        return Track(
            video_id=row["video_id"] or "",
            title=row["title"] or "Unknown Title",
            artist=row["artist"] or "Unknown Artist",
            album=row["album"] or "",
            genre=row["genre"] or "Uncategorized",
            duration=float(row["duration"] or 0.0),
            release_year=row["release_year"] or "",
            track_number=row["track_number"] or "",
            thumbnail_url=row["thumbnail_url"] or "",
            webpage_url=row["webpage_url"] or "",
            local_path=row["local_path"],
            playlist_tag=row["playlist_tag"] or "",
            bitrate_kbps=int(row["bitrate_kbps"] or 0),
            file_size_bytes=int(row["file_size_bytes"] or 0),
            source_kind="local",
            item_type="track",
        )

    def get_tracks(self, genre_filter: Optional[str] = None, query: str = "", playlist_filter: Optional[str] = None) -> list[Track]:
        """Return indexed local tracks filtered by genre, playlist tag, or search text."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tracks ORDER BY genre COLLATE NOCASE, artist COLLATE NOCASE, title COLLATE NOCASE").fetchall()
        tracks = [self._row_to_track(r) for r in rows if Path(r["local_path"]).is_file()]
        if genre_filter and genre_filter.lower() != "all":
            gf = genre_filter.lower()
            tracks = [t for t in tracks if t.genre.lower() == gf]
        if playlist_filter and playlist_filter.lower() != "all":
            pf = playlist_filter.lower()
            tracks = [t for t in tracks if t.playlist_tag.lower() == pf]
        if query:
            q = query.strip().lower()
            tracks = [
                t for t in tracks
                if q in t.title.lower() or q in t.artist.lower() or q in t.album.lower() or q in t.genre.lower()
            ]
        return tracks

    def get_local_genres(self) -> list[tuple[str, int]]:
        """Return [(genre_name, count), ...] from indexed local songs."""
        tracks = self.get_tracks()
        counts: dict[str, int] = {}
        for t in tracks:
            g = t.genre or "Uncategorized"
            counts[g] = counts.get(g, 0) + 1
        return sorted(counts.items(), key=lambda x: x[0].lower())

    def get_local_playlist_tags(self) -> list[tuple[str, int]]:
        """Return [(playlist_tag, count), ...] for tracks downloaded from playlists."""
        tracks = self.get_tracks()
        counts: dict[str, int] = {}
        for t in tracks:
            if t.playlist_tag:
                counts[t.playlist_tag] = counts.get(t.playlist_tag, 0) + 1
        return sorted(counts.items(), key=lambda x: x[0].lower())

    def find_local_match(self, video_id: str = "", title: str = "", artist: str = "") -> Optional[Track]:
        """Match a streaming track against local MP3s by video_id or title/artist."""
        with self._connect() as conn:
            if video_id:
                row = conn.execute("SELECT * FROM tracks WHERE video_id = ? LIMIT 1", (video_id,)).fetchone()
                if row and Path(row["local_path"]).is_file():
                    return self._row_to_track(row)
            if title and artist:
                row = conn.execute(
                    "SELECT * FROM tracks WHERE LOWER(title) = LOWER(?) AND LOWER(artist) = LOWER(?) LIMIT 1",
                    (title.strip(), artist.strip()),
                ).fetchone()
                if row and Path(row["local_path"]).is_file():
                    return self._row_to_track(row)
        return None

    def annotate_local_status(self, tracks: list[Track]) -> list[Track]:
        """Attach local_path onto remote tracks if already downloaded."""
        for t in tracks:
            if t.item_type == "track" and not t.local_path:
                match = self.find_local_match(t.video_id, t.title, t.artist)
                if match:
                    t.local_path = match.local_path
                    t.bitrate_kbps = match.bitrate_kbps
        return tracks

    def delete_track(self, local_path: str, cleanup_empty_dir: bool = True) -> tuple[bool, str]:
        """Safely delete an MP3 from disk, update SQLite index, and optionally remove empty genre dir."""
        target = Path(local_path)
        if not target.exists():
            with self._connect() as conn:
                conn.execute("DELETE FROM tracks WHERE local_path = ?", (local_path,))
            return True, "Removed stale entry from index."

        last_err: Optional[Exception] = None
        for _ in range(10):
            try:
                os.remove(target)
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.15)
            except OSError as exc:
                last_err = exc
                break

        if last_err is not None:
            return False, f"Failed to delete file: {last_err}"

        with self._connect() as conn:
            conn.execute("DELETE FROM tracks WHERE local_path = ?", (local_path,))

        # Clean up empty genre subfolder (never delete music_root itself)
        if cleanup_empty_dir:
            parent = target.parent
            try:
                if parent != self.music_root and parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
            except Exception:
                pass

        return True, f"Deleted {target.name}"
