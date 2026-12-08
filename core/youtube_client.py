"""YouTube / YouTube Music search, auth, genre/mood categories, and stream resolver."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

import yt_dlp
from ytmusicapi import YTMusic

from core.models import AuthState, PlaylistInfo, Track, get_app_data_dir, infer_genre_name


def _parse_duration_str(val: Any) -> float:
    """Convert '3:45' or int seconds into float seconds."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text:
        return 0.0
    parts = text.split(":")
    try:
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return float(nums[0] * 60 + nums[1])
        if len(nums) == 3:
            return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    except ValueError:
        pass
    return 0.0


def _best_thumbnail(thumbnails: Any) -> str:
    if isinstance(thumbnails, str):
        return thumbnails
    if isinstance(thumbnails, list) and thumbnails:
        # Pick highest width/height
        best = max(
            (t for t in thumbnails if isinstance(t, dict) and t.get("url")),
            key=lambda t: int(t.get("width", 0) or 0) * int(t.get("height", 0) or 0),
            default=None,
        )
        if best:
            return str(best["url"])
    return ""


def _join_artists(artists: Any, fallback: str = "Unknown Artist") -> str:
    if isinstance(artists, str) and artists.strip():
        return artists.strip()
    if isinstance(artists, list):
        names = [str(a.get("name", "")).strip() for a in artists if isinstance(a, dict) and a.get("name")]
        if names:
            return ", ".join(names)
    return fallback


class YouTubeClient:
    """Unified wrapper over ytmusicapi and yt-dlp supporting Guest Mode and optional login."""

    def __init__(self, auth_state: Optional[AuthState] = None, app_data_dir: Optional[Path] = None) -> None:
        self.app_data_dir = app_data_dir or get_app_data_dir()
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        self.auth_state = auth_state or AuthState(mode="guest")
        self.ytm: YTMusic = self._build_ytmusic(self.auth_state)

    def _build_ytmusic(self, auth: AuthState) -> YTMusic:
        try:
            if auth.mode in ("ytmusic_headers", "ytmusic_oauth") and auth.headers_path and Path(auth.headers_path).is_file():
                return YTMusic(auth.headers_path)
            if auth.mode == "cookies" and auth.headers_path and Path(auth.headers_path).is_file():
                return YTMusic(auth.headers_path)
        except Exception:
            pass
        return YTMusic()

    def reload_auth(self, auth_state: AuthState) -> None:
        self.auth_state = auth_state
        self.ytm = self._build_ytmusic(auth_state)

    def ytdlp_auth_opts(self) -> dict[str, Any]:
        """Return yt-dlp auth options based on current AuthState."""
        opts: dict[str, Any] = {}
        if self.auth_state.mode == "cookies":
            if self.auth_state.cookies_path and Path(self.auth_state.cookies_path).is_file():
                opts["cookiefile"] = self.auth_state.cookies_path
            elif self.auth_state.browser:
                opts["cookiesfrombrowser"] = (self.auth_state.browser,)
        elif self.auth_state.cookies_path and Path(self.auth_state.cookies_path).is_file():
            opts["cookiefile"] = self.auth_state.cookies_path
        return opts

    # ------------------------------------------------------------------
    # Authentication Flows
    # ------------------------------------------------------------------
    def login_with_browser_cookies(self, browser: str) -> tuple[bool, str, AuthState]:
        """Extract/verify cookies from Chrome, Brave, Edge, or Firefox via yt-dlp."""
        browser = browser.strip().lower()
        cookies_txt = self.app_data_dir / "cookies.txt"
        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "cookiesfrombrowser": (browser,),
            "cookiefile": str(cookies_txt),
            "extract_flat": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # Touch cookie jar & validate against YouTube Music
                jar = ydl.cookiejar
                yt_cookies = [c for c in jar if "youtube.com" in getattr(c, "domain", "")]
                has_auth = any(c.name in {"SAPISID", "__Secure-3PAPISID", "SID", "__Secure-1PSID"} for c in yt_cookies)
                if not yt_cookies:
                    return (
                        False,
                        f"No YouTube cookies found in {browser.title()}. Sign into music.youtube.com in {browser.title()} first (or try Firefox / headers_auth.json).",
                        AuthState(mode="guest"),
                    )
                if not has_auth:
                    return (
                        False,
                        f"Found {browser.title()} cookies, but you are not signed into a Google/YouTube account in {browser.title()}.",
                        AuthState(mode="guest"),
                    )

                # Save Netscape cookies.txt for subsequent requests
                try:
                    jar.save(str(cookies_txt), ignore_discard=True, ignore_expires=True)
                except Exception:
                    pass

                # Also build a headers_auth.json if SAPISID + Cookie header can be synthesized for ytmusicapi
                headers_path = self._try_build_ytm_headers_from_jar(yt_cookies)
                account_label = f"{browser.title()} Account"
                new_auth = AuthState(
                    mode="cookies",
                    browser=browser,
                    account_name=account_label,
                    cookies_path=str(cookies_txt) if cookies_txt.is_file() else "",
                    headers_path=str(headers_path) if headers_path else "",
                )
                self.reload_auth(new_auth)
                if headers_path:
                    try:
                        info = self.ytm.get_account_info()
                        if isinstance(info, dict) and info.get("accountName"):
                            new_auth.account_name = str(info["accountName"])
                    except Exception:
                        pass
                return True, f"Logged in via {browser.title()} cookies ({new_auth.account_name}).", new_auth
        except Exception as exc:
            msg = str(exc)
            if "could not copy" in msg.lower() or "permission" in msg.lower() or "dpapi" in msg.lower() or "app-bound" in msg.lower():
                return (
                    False,
                    f"Could not read {browser.title()} cookies ({msg}). On Windows 11, close {browser.title()} completely first, use Firefox, or import headers_auth.json.",
                    AuthState(mode="guest"),
                )
            return False, f"Browser cookie login failed: {msg}", AuthState(mode="guest")

    def _try_build_ytm_headers_from_jar(self, yt_cookies: list[Any]) -> Optional[Path]:
        """Synthesize ytmusicapi browser headers JSON from extracted YouTube cookies if possible."""
        cookie_pairs = [f"{c.name}={c.value}" for c in yt_cookies if c.name and c.value]
        if not cookie_pairs:
            return None
        cookie_str = "; ".join(cookie_pairs)
        headers_data = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/json",
            "X-Goog-AuthUser": "0",
            "x-origin": "https://music.youtube.com",
            "Origin": "https://music.youtube.com",
            "Cookie": cookie_str,
        }
        out = self.app_data_dir / "headers_auth.json"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(headers_data, fh, indent=2)
        try:
            test_ytm = YTMusic(str(out))
            test_ytm.get_library_playlists(limit=1)
            return out
        except Exception:
            try:
                out.unlink()
            except Exception:
                pass
            return None

    def login_with_headers_or_oauth(self, source_input: str) -> tuple[bool, str, AuthState]:
        """Import ytmusicapi headers_auth.json / oauth.json path or raw HTTP header text."""
        raw = source_input.strip().strip('"').strip("'")
        if not raw:
            return False, "Please provide a path to headers_auth.json / oauth.json or paste raw request headers.", AuthState(mode="guest")

        candidate = Path(raw)
        dest_headers = self.app_data_dir / "headers_auth.json"
        dest_oauth = self.app_data_dir / "oauth.json"

        try:
            if candidate.is_file():
                with open(candidate, "r", encoding="utf-8") as fh:
                    parsed = json.load(fh)
                is_oauth = isinstance(parsed, dict) and ("access_token" in parsed or "refresh_token" in parsed)
                dest = dest_oauth if is_oauth else dest_headers
                shutil.copy2(candidate, dest)
                mode = "ytmusic_oauth" if is_oauth else "ytmusic_headers"
                ytm = YTMusic(str(dest))
                acc_name = self._fetch_account_name(ytm, fallback="YouTube Music")
                auth = AuthState(mode=mode, account_name=acc_name, headers_path=str(dest))
                self.reload_auth(auth)
                return True, f"Logged in via {candidate.name} ({acc_name}).", auth

            # Otherwise treat as JSON string or raw HTTP headers pasted directly
            if raw.startswith("{"):
                parsed = json.loads(raw)
                is_oauth = isinstance(parsed, dict) and ("access_token" in parsed or "refresh_token" in parsed)
                dest = dest_oauth if is_oauth else dest_headers
                with open(dest, "w", encoding="utf-8") as fh:
                    json.dump(parsed, fh, indent=2)
                mode = "ytmusic_oauth" if is_oauth else "ytmusic_headers"
                ytm = YTMusic(str(dest))
                acc_name = self._fetch_account_name(ytm, fallback="YouTube Music")
                auth = AuthState(mode=mode, account_name=acc_name, headers_path=str(dest))
                self.reload_auth(auth)
                return True, f"Logged in via pasted JSON ({acc_name}).", auth

            # Parse raw HTTP headers (e.g. Cookie: ... / X-Goog-AuthUser: 0)
            from ytmusicapi import setup as ytm_setup

            ytm_setup(filepath=str(dest_headers), headers_raw=raw)
            ytm = YTMusic(str(dest_headers))
            acc_name = self._fetch_account_name(ytm, fallback="YouTube Music")
            auth = AuthState(mode="ytmusic_headers", account_name=acc_name, headers_path=str(dest_headers))
            self.reload_auth(auth)
            return True, f"Logged in via pasted headers ({acc_name}).", auth
        except Exception as exc:
            return False, f"Auth import failed: {exc}", AuthState(mode="guest")

    def _fetch_account_name(self, ytm: YTMusic, fallback: str = "YouTube Account") -> str:
        try:
            info = ytm.get_account_info()
            if isinstance(info, dict) and info.get("accountName"):
                return str(info["accountName"])
        except Exception:
            pass
        return fallback

    def logout(self) -> AuthState:
        self.auth_state = AuthState(mode="guest")
        self.ytm = YTMusic()
        return self.auth_state

    # ------------------------------------------------------------------
    # Search & Browse (Guest + Authenticated)
    # ------------------------------------------------------------------
    def search(self, query: str, mode: str = "songs", limit: int = 25) -> list[Track]:
        """Search YouTube Music or YouTube URLs for tracks, albums, or playlists."""
        q = query.strip()
        if not q:
            return []

        # Direct YouTube / YouTube Music URL handling
        if q.startswith("http://") or q.startswith("https://"):
            return self._search_direct_url(q)

        results: list[Track] = []
        ytm_filter = {
            "songs": "songs",
            "videos": "videos",
            "playlists": "playlists",
            "albums": "albums",
            "all": None,
        }.get(mode, "songs")

        try:
            raw_items = self.ytm.search(q, filter=ytm_filter, limit=limit)
            for item in raw_items:
                t = self._ytm_item_to_track(item)
                if t is not None:
                    results.append(t)
        except Exception:
            pass

        if results:
            return results[:limit]

        # Fallback to yt-dlp ytsearch
        return self._ytdlp_search(q, limit=min(limit, 15))

    def _search_direct_url(self, url: str) -> list[Track]:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            **self.ytdlp_auth_opts(),
        }
        tracks: list[Track] = []
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            return []
        if "entries" in info and info["entries"]:
            pl_title = info.get("title", "YouTube Playlist")
            pl_id = str(info.get("id") or url)
            for idx, entry in enumerate(info["entries"], start=1):
                if not entry:
                    continue
                t = self._ytdlp_entry_to_track(entry, playlist_tag=pl_title, track_num=str(idx))
                t.source_playlist_id = pl_id
                tracks.append(t)
        else:
            tracks.append(self._ytdlp_entry_to_track(info))
        return tracks

    def _ytdlp_search(self, query: str, limit: int = 12) -> list[Track]:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            **self.ytdlp_auth_opts(),
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        entries = info.get("entries", []) if isinstance(info, dict) else []
        return [self._ytdlp_entry_to_track(e) for e in entries if e]

    def _ytm_item_to_track(self, item: dict[str, Any], default_genre: str = "Uncategorized") -> Optional[Track]:
        res_type = item.get("resultType", "")
        if res_type in ("artist", "profile"):
            return None

        thumb = _best_thumbnail(item.get("thumbnails"))
        if res_type in ("playlist", "album"):
            browse_id = item.get("browseId", "")
            pl_id = item.get("playlistId", "") or browse_id
            if not pl_id:
                return None
            title = item.get("title", "Untitled")
            artist = _join_artists(item.get("artists") or item.get("author"), fallback="YouTube Music")
            year = str(item.get("year") or "")
            count_raw = item.get("itemCount")
            try:
                count_int = int(str(count_raw).replace(",", "")) if count_raw else 0
            except ValueError:
                count_int = 0
            genre = default_genre
            if not genre or genre == "Uncategorized":
                genre = infer_genre_name(None, title=title, artist=artist, album=title if res_type == "album" else "")
            return Track(
                video_id=pl_id,
                playlist_id=pl_id,
                title=title,
                artist=artist,
                album=title if res_type == "album" else "",
                genre=genre,
                release_year=year,
                thumbnail_url=thumb,
                webpage_url=f"https://music.youtube.com/playlist?list={pl_id}",
                item_type="album" if res_type == "album" else "playlist",
                track_count=count_int,
            )

        vid = item.get("videoId")
        if not vid:
            return None
        title = item.get("title", "Unknown Title")
        artist = _join_artists(item.get("artists"), fallback=item.get("author") or "Unknown Artist")
        album_obj = item.get("album")
        album = album_obj.get("name", "") if isinstance(album_obj, dict) else str(album_obj or "")
        dur = float(item.get("duration_seconds") or 0) or _parse_duration_str(item.get("duration"))
        year = str(item.get("year") or "")
        genre = default_genre
        if not genre or genre == "Uncategorized":
            genre = infer_genre_name(None, title=title, artist=artist, album=album)
        return Track(
            video_id=vid,
            title=title,
            artist=artist,
            album=album,
            genre=genre,
            duration=dur,
            release_year=year,
            thumbnail_url=thumb,
            webpage_url=f"https://music.youtube.com/watch?v={vid}",
            source_kind="stream",
            item_type="track",
        )

    def _ytdlp_entry_to_track(self, entry: dict[str, Any], playlist_tag: str = "", track_num: str = "") -> Track:
        vid = str(entry.get("id") or "")
        title = str(entry.get("track") or entry.get("title") or "Unknown Title")
        artist = str(entry.get("artist") or entry.get("uploader") or entry.get("channel") or "Unknown Artist")
        album = str(entry.get("album") or "")
        genre = infer_genre_name(
            entry.get("genre"),
            tags=entry.get("tags"),
            categories=entry.get("categories"),
            title=title,
            artist=artist,
            album=album,
            playlist_tag=playlist_tag,
            description=str(entry.get("description") or ""),
        )
        dur = float(entry.get("duration") or 0.0)
        year = str(entry.get("release_year") or (entry.get("upload_date", "")[:4] if entry.get("upload_date") else ""))
        thumb = str(entry.get("thumbnail") or _best_thumbnail(entry.get("thumbnails")) or "")
        url = str(entry.get("webpage_url") or entry.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else ""))
        return Track(
            video_id=vid,
            title=title,
            artist=artist,
            album=album,
            genre=genre,
            duration=dur,
            release_year=year,
            track_number=track_num,
            thumbnail_url=thumb,
            webpage_url=url,
            playlist_tag=playlist_tag,
            source_kind="stream",
            item_type="track",
        )

    # ------------------------------------------------------------------
    # Charts, Moods & Genres, Playlists
    # ------------------------------------------------------------------
    def get_mood_categories(self) -> dict[str, list[PlaylistInfo]]:
        """Fetch YouTube Music official Moods & Genres categories (works in Guest Mode)."""
        grouped: dict[str, list[PlaylistInfo]] = {}
        try:
            raw = self.ytm.get_mood_categories()
            for section, items in raw.items():
                plist: list[PlaylistInfo] = []
                for it in items:
                    title = str(it.get("title", "")).strip()
                    params = str(it.get("params", "")).strip()
                    if title and params:
                        plist.append(PlaylistInfo(playlist_id=params, title=title, kind="mood", params=params))
                if plist:
                    grouped[section] = plist
        except Exception:
            pass
        return grouped

    def get_mood_playlists(self, params: str, genre_label: str = "") -> list[PlaylistInfo]:
        """Fetch playlists inside a YouTube Music Mood or Genre."""
        out: list[PlaylistInfo] = []
        try:
            items = self.ytm.get_mood_playlists(params)
            for it in items:
                pid = str(it.get("playlistId") or "")
                if not pid:
                    continue
                out.append(
                    PlaylistInfo(
                        playlist_id=pid,
                        title=str(it.get("title", "Playlist")),
                        subtitle=str(it.get("description") or genre_label),
                        thumbnail_url=_best_thumbnail(it.get("thumbnails")),
                        kind="playlist",
                    )
                )
        except Exception:
            pass
        return out

    def get_charts_tracks(self, country: str = "ZZ") -> list[Track]:
        """Fetch top chart songs/videos in Guest Mode."""
        tracks: list[Track] = []
        try:
            charts = self.ytm.get_charts(country=country)
            for section_key in ("songs", "videos", "trending"):
                sec = charts.get(section_key)
                if isinstance(sec, dict):
                    for item in sec.get("items", []):
                        t = self._ytm_item_to_track(item)
                        if t:
                            tracks.append(t)
        except Exception:
            pass
        if not tracks:
            tracks = self.search("Top Music Hits", mode="songs", limit=20)
        return tracks

    def get_playlist_tracks(self, playlist_id: str, item_type: str = "playlist", genre_hint: str = "") -> tuple[str, list[Track]]:
        """Expand a playlist or album ID into full Track list."""
        tracks: list[Track] = []
        pl_title = "Playlist"
        try:
            if item_type == "album" or playlist_id.startswith("MPRE"):
                data = self.ytm.get_album(playlist_id)
                pl_title = str(data.get("title") or "Album")
                album_artists = _join_artists(data.get("artists"), "Unknown Artist")
                album_thumb = _best_thumbnail(data.get("thumbnails"))
                year = str(data.get("year") or "")
                for idx, item in enumerate(data.get("tracks", []), start=1):
                    t = self._ytm_item_to_track(item, default_genre=genre_hint or "Uncategorized")
                    if t:
                        t.album = pl_title
                        if t.artist == "Unknown Artist":
                            t.artist = album_artists
                        if not t.thumbnail_url:
                            t.thumbnail_url = album_thumb
                        t.release_year = t.release_year or year
                        t.track_number = str(idx)
                        t.playlist_tag = pl_title
                        t.source_playlist_id = playlist_id
                        if t.genre == "Uncategorized":
                            t.genre = infer_genre_name(None, title=t.title, artist=t.artist, album=t.album, playlist_tag=pl_title)
                        tracks.append(t)
            else:
                data = self.ytm.get_playlist(playlist_id, limit=200)
                pl_title = str(data.get("title") or "Playlist")
                pl_genre = genre_hint or infer_genre_name(None, title=pl_title, description=str(data.get("description") or ""))
                for idx, item in enumerate(data.get("tracks", []), start=1):
                    t = self._ytm_item_to_track(item, default_genre=pl_genre or "Uncategorized")
                    if t:
                        t.track_number = str(idx)
                        t.playlist_tag = pl_title
                        t.source_playlist_id = playlist_id
                        if t.genre == "Uncategorized":
                            t.genre = infer_genre_name(None, title=t.title, artist=t.artist, album=t.album, playlist_tag=pl_title)
                        tracks.append(t)
        except Exception:
            pass

        if tracks:
            return pl_title, tracks

        # Fallback to yt-dlp playlist extraction
        url = f"https://www.youtube.com/playlist?list={playlist_id}" if not playlist_id.startswith("http") else playlist_id
        return pl_title, self._search_direct_url(url)

    # ------------------------------------------------------------------
    # Logged-In Personal Library
    # ------------------------------------------------------------------
    def get_liked_songs(self, limit: int = 100) -> list[Track]:
        if not self.auth_state.is_authenticated:
            return []
        if self.auth_state.headers_path and Path(self.auth_state.headers_path).is_file():
            try:
                data = self.ytm.get_liked_songs(limit=limit)
                out: list[Track] = []
                for idx, item in enumerate(data.get("tracks", []), start=1):
                    t = self._ytm_item_to_track(item)
                    if t:
                        t.track_number = str(idx)
                        t.playlist_tag = "Liked Songs"
                        t.source_playlist_id = "LM"
                        out.append(t)
                if out:
                    return out
            except Exception:
                pass
        # Fallback via yt-dlp LM playlist using browser cookies
        try:
            _, tracks = self.get_playlist_tracks("LM")
            for t in tracks:
                t.playlist_tag = "Liked Songs"
            return tracks[:limit]
        except Exception:
            return []

    def get_library_playlists(self, limit: int = 50) -> list[PlaylistInfo]:
        if not self.auth_state.is_authenticated:
            return []
        out: list[PlaylistInfo] = []
        if self.auth_state.headers_path and Path(self.auth_state.headers_path).is_file():
            try:
                items = self.ytm.get_library_playlists(limit=limit)
                for it in items:
                    pid = str(it.get("playlistId") or "")
                    if not pid:
                        continue
                    out.append(
                        PlaylistInfo(
                            playlist_id=pid,
                            title=str(it.get("title", "Untitled Playlist")),
                            subtitle=str(it.get("description") or ""),
                            thumbnail_url=_best_thumbnail(it.get("thumbnails")),
                            track_count=int(it.get("count") or 0) if str(it.get("count", "")).isdigit() else 0,
                            kind="playlist",
                        )
                    )
            except Exception:
                pass
        return out

    def get_history(self) -> list[Track]:
        if not self.auth_state.is_authenticated:
            return []
        if self.auth_state.headers_path and Path(self.auth_state.headers_path).is_file():
            try:
                items = self.ytm.get_history()
                out: list[Track] = []
                for item in items:
                    t = self._ytm_item_to_track(item)
                    if t:
                        out.append(t)
                if out:
                    return out
            except Exception:
                pass
        # Fallback via yt-dlp YouTube Watch History feed
        try:
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "playlistend": 40,
                **self.ytdlp_auth_opts(),
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info("https://www.youtube.com/feed/history", download=False)
            entries = info.get("entries", []) if isinstance(info, dict) else []
            return [self._ytdlp_entry_to_track(e) for e in entries if e]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Stream & Metadata Resolution
    # ------------------------------------------------------------------
    def resolve_stream_url(self, track: Track) -> tuple[str, Track]:
        """Resolve highest-quality direct audio stream URL and enrich track metadata."""
        url = track.webpage_url or f"https://www.youtube.com/watch?v={track.video_id}"
        ydl_opts: dict[str, Any] = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            **self.ytdlp_auth_opts(),
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        stream_url = str(info.get("url") or "")
        if not stream_url and info.get("requested_formats"):
            stream_url = str(info["requested_formats"][-1].get("url") or "")

        enriched = Track(
            video_id=track.video_id or str(info.get("id") or ""),
            title=track.title if track.title != "Unknown Title" else str(info.get("track") or info.get("title") or "Unknown Title"),
            artist=track.artist if track.artist != "Unknown Artist" else str(info.get("artist") or info.get("uploader") or "Unknown Artist"),
            album=track.album or str(info.get("album") or ""),
            genre=track.genre if track.genre != "Uncategorized" else infer_genre_name(
                info.get("genre"),
                tags=info.get("tags"),
                categories=info.get("categories"),
                title=track.title,
                artist=track.artist,
                album=track.album,
                playlist_tag=track.playlist_tag,
                description=str(info.get("description") or ""),
            ),
            duration=track.duration or float(info.get("duration") or 0.0),
            release_year=track.release_year or str(info.get("release_year") or (info.get("upload_date", "")[:4] if info.get("upload_date") else "")),
            track_number=track.track_number,
            thumbnail_url=track.thumbnail_url or str(info.get("thumbnail") or _best_thumbnail(info.get("thumbnails")) or ""),
            webpage_url=str(info.get("webpage_url") or url),
            local_path=track.local_path,
            playlist_tag=track.playlist_tag,
            bitrate_kbps=int(info.get("abr") or 0),
            source_kind="stream",
            item_type="track",
        )
        return stream_url, enriched
