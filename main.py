"""RedBeat Elite v2.0 (ytm-red-tui) — Crimson & Obsidian YouTube Music TUI.

Created by Dr. Tanuj Kumar Yadav — TKYLabs.in (tkylabs.in@gmail.com)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

# Plug-and-play bootstrap before importing third-party libraries
if os.environ.get("REDBEAT_SKIP_BOOTSTRAP") != "1":
    from bootstrap import ensure_environment

    ensure_environment(auto_install_system=True)

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, ListItem, ListView

from core.dedup import scan_duplicates
from core.downloader import Downloader
from core.env_check import EnvStatus, run_startup_checks
from core.library import LocalLibrary
from core.models import AuthState, DownloadProgress, PlaylistInfo, Track
from core.player import AudioPlayer
from core.youtube_client import YouTubeClient
from ui.widgets import (
    AlreadyDownloadedModal,
    BottomWatermarkBar,
    DeleteConfirmModal,
    DuplicateManagerModal,
    HeaderBar,
    LoginModal,
    NowPlayingCard,
    PlayerBar,
    PlaylistDownloadChoiceModal,
    SeekBar,
    SplashScreen,
    StartupCheckModal,
)


class RedBeatApp(App[None]):
    """RedBeat Elite v2.0 — Search, stream, download, organize, deduplicate, and play YouTube Music."""

    TITLE = "RedBeat Elite v2.0"
    CSS_PATH = str(Path(__file__).parent / "ui" / "theme.tcss")

    BINDINGS = [
        Binding("1", "switch_tab('search')", "Search", show=True),
        Binding("2", "switch_tab('library')", "YT Library", show=True),
        Binding("3", "switch_tab('local')", "Local MP3s", show=True),
        Binding("4", "switch_tab('genres')", "Genres", show=True),
        Binding("slash", "focus_search", "Search Box", show=False),
        Binding("space", "toggle_pause", "Play/Pause", show=True),
        Binding("p", "prev_track", "Prev", show=True),
        Binding("n", "next_track", "Next", show=True),
        Binding("d", "download_selected", "Download MP3", show=True),
        Binding("x", "toggle_batch_select", "Select", show=True),
        Binding("f", "open_dup_filter", "Dup/Wave Filter", show=True),
        Binding("delete", "delete_selected", "Delete MP3", show=True),
        Binding("l", "cycle_loop", "Loop", show=True),
        Binding("ctrl+l", "open_login", "Account", show=True),
        Binding("left", "seek_back", "Seek -5s", show=False),
        Binding("right", "seek_fwd", "Seek +5s", show=False),
        Binding("plus,equal", "vol_up", "Vol +", show=False),
        Binding("minus,underscore", "vol_down", "Vol -", show=False),
        Binding("ctrl+q", "quit_app", "Quit", show=True),
    ]

    def __init__(self, env_status: EnvStatus, show_splash: bool = True) -> None:
        super().__init__()
        self.env_status = env_status
        self.show_splash = show_splash
        self.library = LocalLibrary(music_root=env_status.music_root, app_data_dir=env_status.app_data_dir)
        self.config = self.library.load_config()
        self.auth_state: AuthState = self.library.load_auth_state()
        self.auto_filter_enabled: bool = bool(self.config.get("auto_filter", False))

        self.yt_client = YouTubeClient(auth_state=self.auth_state, app_data_dir=env_status.app_data_dir)
        self.player = AudioPlayer(
            initial_volume=int(self.config.get("volume", 85)),
            loop_mode=str(self.config.get("loop_mode", "off")),
        )
        self.downloader = Downloader(
            yt_client=self.yt_client,
            library=self.library,
            music_root=env_status.music_root,
            on_progress=self._on_download_progress_thread,
            on_complete=self._on_download_complete_thread,
        )

        self.active_tab: str = "search"
        self.search_mode: str = "songs"
        self.library_subtab: str = "liked"
        self.local_genre_filter: str = "all"

        self.current_tracks: list[Track] = []
        self.selected_track: Optional[Track] = None
        self.selected_local_paths: set[str] = set()
        self.last_progress: Optional[DownloadProgress] = None
        self.mood_categories: dict[str, list[PlaylistInfo]] = {}
        self.genre_sidebar_items: list[tuple[str, object]] = []
        self._dup_modal_open: bool = False

    # ------------------------------------------------------------------
    # Compose Layout
    # ------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield HeaderBar(id="header-bar")
        with Horizontal(id="workspace"):
            with Vertical(id="left-pane"):
                # --- Search / Browse Toolbar ---
                with Horizontal(id="search-toolbar", classes="toolbar-row"):
                    yield Input(
                        placeholder="Search songs, artists, albums, playlists, or paste a YouTube URL...",
                        id="search-input",
                        classes="search-input",
                    )
                    yield Button("Search", id="btn-search", classes="red-btn")
                    yield Button("⬇ Playlist", id="btn-download-all", classes="secondary-btn")
                    yield Button("▶ Play All", id="btn-play-all", classes="secondary-btn")

                with Horizontal(id="search-modes", classes="subtab-row"):
                    yield Button("Songs", id="mode-songs", classes="pill-btn -active")
                    yield Button("Playlists", id="mode-playlists", classes="pill-btn")
                    yield Button("Albums", id="mode-albums", classes="pill-btn")
                    yield Button("Videos", id="mode-videos", classes="pill-btn")
                    yield Button("Top Charts", id="mode-charts", classes="pill-btn")

                with Horizontal(id="library-subtabs", classes="subtab-row"):
                    yield Button("❤ Liked Songs", id="lib-liked", classes="pill-btn -active")
                    yield Button("📁 Playlists", id="lib-playlists", classes="pill-btn")
                    yield Button("🕒 History", id="lib-history", classes="pill-btn")
                    yield Button("🎭 Moods & Genres", id="lib-moods", classes="pill-btn")

                # --- Local Downloads Toolbars ---
                with Horizontal(id="local-toolbar", classes="toolbar-row"):
                    yield Input(
                        placeholder="Filter by #number (e.g. #2), date (2026-12-15), title, artist, or genre...",
                        id="local-filter-input",
                        classes="search-input",
                    )
                    yield Button("↻ Refresh", id="btn-rescan", classes="secondary-btn")
                    yield Button("▶ Play All", id="btn-local-play-all", classes="red-btn")

                with Horizontal(id="local-actions-row", classes="subtab-row"):
                    yield Button("〰 Dedup/Wave", id="btn-dup-filter", classes="pill-btn")
                    yield Button("Auto-Filter: OFF", id="btn-auto-filter", classes="pill-btn")
                    yield Button("☑ Select(X)", id="btn-batch-toggle", classes="pill-btn")
                    yield Button("🗑 Del Sel", id="btn-batch-delete", classes="pill-btn")

                with Vertical(id="guest-banner"):
                    yield Label("● GUEST MODE ACTIVE — Sign in optionally for personal YouTube Library", classes="guest-banner-title")
                    yield Label(
                        "Search, charts, moods, streaming & MP3 downloads work without login. "
                        "Login unlocks Liked Songs, Saved Playlists & Listen History.",
                        classes="guest-banner-desc",
                    )
                    yield Button("🔑 Login with Browser Cookies or headers_auth.json (Ctrl+L)", id="btn-guest-login", classes="red-btn")

                yield Label("Ready — Loading YouTube Music Charts...", id="pane-status-line")

                with Horizontal(id="genres-split"):
                    yield ListView(id="genres-list")
                    yield DataTable(id="track-table", cursor_type="row", zebra_stripes=True)

            yield NowPlayingCard(id="right-pane")

        yield PlayerBar(id="player-bar")
        yield BottomWatermarkBar(id="bottom-watermark")

    def on_mount(self) -> None:
        header = self.query_one("#header-bar", HeaderBar)
        header.set_auth_state(self.auth_state)

        table = self.query_one("#track-table", DataTable)
        table.add_columns("#", "Title", "Artist", "Time", "Genre", "Date", "Status")

        self._update_auto_filter_btn()
        self._update_tab_visibility()
        self.query_one("#player-bar", PlayerBar).update_state(self.player.get_state())

        self.set_interval(0.35, self._poll_playback)

        if self.show_splash:
            self.push_screen(SplashScreen(), lambda _: self._check_startup_warnings())
        else:
            self._check_startup_warnings()

        self.load_local_library_bg(trigger_autofilter=False)
        self.load_charts_bg()
        self.load_mood_categories_bg()

    def _check_startup_warnings(self) -> None:
        if self.env_status.missing_critical:
            self.push_screen(StartupCheckModal(self.env_status))

    def on_resize(self) -> None:
        if self.current_tracks:
            self._populate_table(self.current_tracks)

    def _update_auto_filter_btn(self) -> None:
        btn = self.query_one("#btn-auto-filter", Button)
        if self.auto_filter_enabled:
            btn.label = "Auto-Filter: ON"
            btn.add_class("-on")
        else:
            btn.label = "Auto-Filter: OFF"
            btn.remove_class("-on")

    def _update_tab_visibility(self) -> None:
        is_search = self.active_tab == "search"
        is_library = self.active_tab == "library"
        is_local = self.active_tab == "local"
        is_genres = self.active_tab == "genres"

        self.query_one("#search-toolbar").display = is_search
        self.query_one("#search-modes").display = is_search
        self.query_one("#library-subtabs").display = is_library
        self.query_one("#local-toolbar").display = is_local
        self.query_one("#local-actions-row").display = is_local
        self.query_one("#guest-banner").display = is_library and not self.auth_state.is_authenticated
        self.query_one("#genres-list").display = is_genres

    def _set_status(self, message: str) -> None:
        self.query_one("#pane-status-line", Label).update(message)

    # ------------------------------------------------------------------
    # Table Population & Helpers
    # ------------------------------------------------------------------
    def _populate_table(self, tracks: list[Track], status_msg: Optional[str] = None) -> None:
        self.library.annotate_local_status(tracks)
        self.current_tracks = tracks
        table = self.query_one("#track-table", DataTable)
        prev_cursor = table.cursor_row
        table.clear()

        term_w = self.size.width or 120
        title_max = 16 if term_w < 92 else (24 if term_w < 115 else 34)
        artist_max = 12 if term_w < 92 else (16 if term_w < 115 else 22)
        genre_max = 10 if term_w < 92 else 14

        for idx, t in enumerate(tracks):
            first_col = t.number_str if t.track_index > 0 else t.display_icon
            genre_col = (t.genre or "Uncategorized")[:genre_max]
            title_col = t.title[:title_max] + ("…" if len(t.title) > title_max else "")
            artist_col = t.artist[:artist_max] + ("…" if len(t.artist) > artist_max else "")
            date_col = t.downloaded_date_short if t.downloaded_at else (t.release_year or "—")

            if t.local_path and t.local_path in self.selected_local_paths:
                status_col = f"[☑ #{t.track_index}]" if t.track_index > 0 else "[☑ SEL]"
            else:
                status_col = t.status_badge

            table.add_row(
                first_col,
                title_col,
                artist_col,
                t.duration_str,
                genre_col,
                date_col,
                status_col,
                key=str(idx),
            )

        if status_msg is not None:
            self._set_status(status_msg)
        if tracks:
            if 0 <= prev_cursor < len(tracks):
                table.move_cursor(row=prev_cursor)
            self.selected_track = tracks[0]
            self.query_one("#right-pane", NowPlayingCard).update_track(self._display_card_track(), self.player.get_state())

    def _display_card_track(self) -> Optional[Track]:
        state = self.player.get_state()
        return state.track or self.selected_track

    def _get_cursor_track(self) -> Optional[Track]:
        table = self.query_one("#track-table", DataTable)
        if table.row_count == 0 or not self.current_tracks:
            return None
        row_idx = table.cursor_row
        if 0 <= row_idx < len(self.current_tracks):
            return self.current_tracks[row_idx]
        return None

    # ------------------------------------------------------------------
    # Background Data Loaders & Auto-Filter
    # ------------------------------------------------------------------
    @work(thread=True)
    def load_local_library_bg(self, trigger_autofilter: bool = False) -> None:
        tracks = self.library.scan_library()
        if self.active_tab == "local":
            self.call_from_thread(
                self._populate_table,
                tracks,
                f"Local Library: {len(tracks)} numbered MP3s in {self.library.music_root}",
            )
        elif self.active_tab == "genres":
            self.call_from_thread(self._refresh_genres_sidebar)

        if trigger_autofilter and self.auto_filter_enabled and len(tracks) > 1:
            res = scan_duplicates(
                tracks,
                mode="both",
                library_updater=lambda t: self.library.upsert_track(t),
            )
            if res.candidates:
                self.call_from_thread(self._open_duplicate_modal, tracks, True)

    @work(thread=True)
    def _run_autofilter_check_bg(self) -> None:
        tracks = self.library.get_tracks()
        if len(tracks) < 2:
            return
        res = scan_duplicates(
            tracks,
            mode="both",
            library_updater=lambda t: self.library.upsert_track(t),
        )
        if res.candidates:
            self.call_from_thread(self._open_duplicate_modal, tracks, True)

    def _open_duplicate_modal(self, tracks: Optional[list[Track]] = None, auto_triggered: bool = False) -> None:
        if self._dup_modal_open:
            return
        all_local = tracks if tracks is not None else self.library.scan_library()
        if not all_local:
            self._set_status("No local MP3 files in RedBeat_Music to filter.")
            return
        self._dup_modal_open = True

        def _after_dup(paths_to_delete: list[str]) -> None:
            self._dup_modal_open = False
            if not paths_to_delete:
                return
            for p in paths_to_delete:
                self.player.release_if_playing_path(p)
                self.selected_local_paths.discard(p)
            count, errs = self.library.delete_tracks_batch(paths_to_delete, cleanup_empty_dir=True)
            msg = f"Removed {count} duplicate song(s); freed #{count} number slot(s) for future downloads."
            if errs:
                msg += f" ({len(errs)} error(s))"
            self._refresh_after_local_change(msg)

        self.push_screen(
            DuplicateManagerModal(all_local, self.library, initial_mode="both", auto_triggered=auto_triggered),
            _after_dup,
        )

    def _refresh_after_local_change(self, msg: str) -> None:
        if self.active_tab == "local":
            q = self.query_one("#local-filter-input", Input).value
            self._populate_table(self.library.get_tracks(query=q), msg)
        elif self.active_tab == "genres":
            self._refresh_genres_sidebar()
            self._set_status(msg)
        else:
            local_tracks = self.library.get_tracks()
            local_by_path = {t.local_path for t in local_tracks if t.local_path}
            for t in self.current_tracks:
                if t.local_path and t.local_path not in local_by_path:
                    t.local_path = None
                    t.bitrate_kbps = 0
                    t.track_index = 0
                    t.downloaded_at = ""
            self._populate_table(self.current_tracks, msg)
        self._refresh_player_widgets()

    @work(thread=True)
    def load_charts_bg(self) -> None:
        tracks = self.yt_client.get_charts_tracks()
        if self.active_tab == "search":
            self.call_from_thread(
                self._populate_table,
                tracks,
                f"YouTube Music Top Charts ({len(tracks)} tracks) — Press Enter to stream or [D] to download MP3",
            )

    @work(thread=True)
    def load_mood_categories_bg(self) -> None:
        cats = self.yt_client.get_mood_categories()
        self.mood_categories = cats
        if self.active_tab == "genres":
            self.call_from_thread(self._refresh_genres_sidebar)

    @work(thread=True)
    def perform_search_bg(self, query: str, mode: str) -> None:
        self.call_from_thread(self._set_status, f"Searching YouTube for '{query}' ({mode})...")
        try:
            tracks = self.yt_client.search(query, mode=mode, limit=25)
            self.call_from_thread(
                self._populate_table,
                tracks,
                f"Search results for '{query}': {len(tracks)} items",
            )
        except Exception as exc:
            self.call_from_thread(self._set_status, f"Search failed: {exc}")

    @work(thread=True)
    def expand_playlist_bg(self, playlist_id: str, item_type: str, title: str, genre_hint: str = "") -> None:
        self.call_from_thread(self._set_status, f"Loading tracks from '{title}'...")
        try:
            pl_title, tracks = self.yt_client.get_playlist_tracks(playlist_id, item_type=item_type, genre_hint=genre_hint)
            self.call_from_thread(
                self._populate_table,
                tracks,
                f"{pl_title}: {len(tracks)} tracks — Press Enter to play or [D] / [⬇ Playlist] to download",
            )
        except Exception as exc:
            self.call_from_thread(self._set_status, f"Could not load playlist: {exc}")

    @work(thread=True)
    def load_yt_library_subtab_bg(self, subtab: str) -> None:
        if subtab == "moods":
            cats = self.mood_categories or self.yt_client.get_mood_categories()
            self.mood_categories = cats
            items: list[Track] = []
            for section, plist in cats.items():
                for p in plist:
                    items.append(
                        Track(
                            video_id=p.params,
                            playlist_id=p.params,
                            title=p.title,
                            artist=section,
                            genre=p.title,
                            item_type="playlist",
                            webpage_url="",
                            playlist_tag="__MOOD_CATEGORY__",
                        )
                    )
            self.call_from_thread(
                self._populate_table,
                items,
                f"YouTube Music Moods & Genres ({len(items)} categories) — Press Enter to browse playlists",
            )
            return

        if not self.auth_state.is_authenticated:
            self.call_from_thread(self._populate_table, [], "Guest Mode — Login optionally via [Ctrl+L] to view personal library.")
            return

        if subtab == "liked":
            self.call_from_thread(self._set_status, "Fetching Liked Songs...")
            tracks = self.yt_client.get_liked_songs()
            self.call_from_thread(self._populate_table, tracks, f"Liked Songs: {len(tracks)} tracks")
        elif subtab == "playlists":
            self.call_from_thread(self._set_status, "Fetching Saved & Created Playlists...")
            pls = self.yt_client.get_library_playlists()
            rows = [
                Track(
                    video_id=p.playlist_id,
                    playlist_id=p.playlist_id,
                    title=p.title,
                    artist=p.subtitle or "YouTube Playlist",
                    track_count=p.track_count,
                    thumbnail_url=p.thumbnail_url,
                    item_type="playlist",
                )
                for p in pls
            ]
            self.call_from_thread(self._populate_table, rows, f"Saved Playlists: {len(rows)} playlists (Enter to open)")
        elif subtab == "history":
            self.call_from_thread(self._set_status, "Fetching Listen History...")
            tracks = self.yt_client.get_history()
            self.call_from_thread(self._populate_table, tracks, f"Listen History: {len(tracks)} tracks")

    @work(thread=True)
    def load_mood_playlists_bg(self, params: str, title: str) -> None:
        self.call_from_thread(self._set_status, f"Loading playlists for '{title}'...")
        pls = self.yt_client.get_mood_playlists(params, genre_label=title)
        rows = [
            Track(
                video_id=p.playlist_id,
                playlist_id=p.playlist_id,
                title=p.title,
                artist=title,
                genre=title,
                thumbnail_url=p.thumbnail_url,
                item_type="playlist",
            )
            for p in pls
        ]
        self.call_from_thread(self._populate_table, rows, f"{title}: {len(rows)} playlists (Enter to open)")

    # ------------------------------------------------------------------
    # Genres & Playlists Sidebar
    # ------------------------------------------------------------------
    def _refresh_genres_sidebar(self) -> None:
        lv = self.query_one("#genres-list", ListView)
        lv.clear()
        self.genre_sidebar_items.clear()

        local_genres = self.library.get_local_genres()
        for gname, count in local_genres:
            self.genre_sidebar_items.append(("local_genre", gname))
            lv.append(ListItem(Label(f"📁 {gname} ({count})")))

        local_pls = self.library.get_local_playlist_tags()
        for pname, count in local_pls:
            self.genre_sidebar_items.append(("local_pl", pname))
            lv.append(ListItem(Label(f"💿 {pname[:20]} ({count})")))

        for section, plist in self.mood_categories.items():
            for p in plist:
                self.genre_sidebar_items.append(("yt_mood", p))
                lv.append(ListItem(Label(f"🎭 {p.title[:22]}")))

        if local_genres:
            first_genre = local_genres[0][0]
            tracks = self.library.get_tracks(genre_filter=first_genre)
            self._populate_table(tracks, f"Local Genre '{first_genre}': {len(tracks)} MP3s")
        elif self.mood_categories:
            first_sec = next(iter(self.mood_categories.values()))
            if first_sec:
                self.load_mood_playlists_bg(first_sec[0].params, first_sec[0].title)

    @on(ListView.Selected, "#genres-list")
    def on_genre_sidebar_selected(self, event: ListView.Selected) -> None:
        idx = event.list_view.index
        if idx is None or not (0 <= idx < len(self.genre_sidebar_items)):
            return
        kind, payload = self.genre_sidebar_items[idx]
        if kind == "local_genre":
            tracks = self.library.get_tracks(genre_filter=str(payload))
            self._populate_table(tracks, f"Local Genre '{payload}': {len(tracks)} MP3s")
        elif kind == "local_pl":
            tracks = self.library.get_tracks(playlist_filter=str(payload))
            self._populate_table(tracks, f"Local Playlist '{payload}': {len(tracks)} MP3s")
        elif kind == "yt_mood":
            p: PlaylistInfo = payload  # type: ignore[assignment]
            self.load_mood_playlists_bg(p.params, p.title)

    # ------------------------------------------------------------------
    # Playback Control
    # ------------------------------------------------------------------
    def _play_track(self, track: Track, queue_source: Optional[list[Track]] = None) -> None:
        if track.item_type in ("playlist", "album"):
            if track.playlist_tag == "__MOOD_CATEGORY__":
                self.load_mood_playlists_bg(track.playlist_id, track.title)
            else:
                self.expand_playlist_bg(track.playlist_id, track.item_type, track.title, genre_hint=track.genre)
            return

        if queue_source is not None:
            playable = [t for t in queue_source if t.item_type == "track"]
            idx = 0
            for i, candidate in enumerate(playable):
                if (candidate.local_path and candidate.local_path == track.local_path) or (
                    candidate.video_id and candidate.video_id == track.video_id
                ):
                    idx = i
                    break
            self.player.set_queue(playable, idx)

        self.selected_track = track
        self.player.set_loading(track)
        self._refresh_player_widgets()

        if track.is_local and track.local_path:
            self.player.play_source(track, track.local_path, is_local=True)
            self._set_status(f"▶ Playing {track.number_str}: {track.artist} - {track.title}")
            self._refresh_player_widgets()
        else:
            self._stream_track_bg(track)

    @work(thread=True)
    def _stream_track_bg(self, track: Track) -> None:
        try:
            stream_url, enriched = self.yt_client.resolve_stream_url(track)
            if not stream_url:
                raise RuntimeError("No playable audio stream URL returned by yt-dlp.")
            self.player.play_source(enriched, stream_url, is_local=False)
            self.call_from_thread(self._set_status, f"▶ Streaming: {enriched.artist} - {enriched.title}")
        except Exception as exc:
            self.player.set_error(str(exc))
            self.call_from_thread(self._set_status, f"Playback error: {exc}")
        self.call_from_thread(self._refresh_player_widgets)

    def _poll_playback(self) -> None:
        next_track = self.player.check_track_ended()
        if next_track is not None:
            self._play_track(next_track)
        else:
            self._refresh_player_widgets()

    def _refresh_player_widgets(self) -> None:
        state = self.player.get_state()
        self.query_one("#player-bar", PlayerBar).update_state(state)
        self.query_one("#right-pane", NowPlayingCard).update_track(state.track or self.selected_track, state)

    # ------------------------------------------------------------------
    # Download Callbacks (Thread -> UI)
    # ------------------------------------------------------------------
    def _on_download_progress_thread(self, progress: DownloadProgress) -> None:
        self.last_progress = progress
        try:
            self.call_from_thread(self._apply_download_progress, progress)
        except Exception:
            pass

    def _apply_download_progress(self, progress: DownloadProgress) -> None:
        self.query_one("#right-pane", NowPlayingCard).update_download(progress, self.downloader.pending_count)

    def _on_download_complete_thread(self, saved_track: Track, progress: DownloadProgress) -> None:
        try:
            self.call_from_thread(self._apply_download_complete, saved_track, progress)
        except Exception:
            pass

    def _apply_download_complete(self, saved_track: Track, progress: DownloadProgress) -> None:
        self.query_one("#right-pane", NowPlayingCard).update_download(progress, self.downloader.pending_count)
        self._set_status(
            f"✓ Saved #{saved_track.track_index} to {saved_track.genre}: {Path(saved_track.local_path or '').name}"
        )
        if self.active_tab == "local":
            q = self.query_one("#local-filter-input", Input).value
            self._populate_table(self.library.get_tracks(query=q))
        else:
            for t in self.current_tracks:
                if t.video_id and t.video_id == saved_track.video_id:
                    t.local_path = saved_track.local_path
                    t.bitrate_kbps = saved_track.bitrate_kbps
                    t.track_index = saved_track.track_index
                    t.downloaded_at = saved_track.downloaded_at
            self._populate_table(self.current_tracks)

        if self.auto_filter_enabled and self.downloader.pending_count == 0:
            self._run_autofilter_check_bg()

    # ------------------------------------------------------------------
    # UI Events
    # ------------------------------------------------------------------
    @on(HeaderBar.TabSelected)
    def handle_tab_selected(self, event: HeaderBar.TabSelected) -> None:
        self.action_switch_tab(event.tab_id)

    @on(HeaderBar.AuthClicked)
    def handle_auth_clicked(self) -> None:
        self.action_open_login()

    @on(SeekBar.SeekRequested)
    def handle_seek_requested(self, event: SeekBar.SeekRequested) -> None:
        self.player.seek_percent(event.percent)
        self._refresh_player_widgets()

    @on(PlayerBar.ControlAction)
    def handle_control_action(self, event: PlayerBar.ControlAction) -> None:
        act = event.action
        if act == "prev":
            self.action_prev_track()
        elif act == "toggle_pause":
            self.action_toggle_pause()
        elif act == "next":
            self.action_next_track()
        elif act == "download":
            self.action_download_selected()
        elif act == "delete":
            self.action_delete_selected()
        elif act == "loop":
            self.action_cycle_loop()
        elif act == "vol_down":
            self.action_vol_down()
        elif act == "vol_up":
            self.action_vol_up()

    @on(DataTable.RowHighlighted, "#track-table")
    def on_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if 0 <= event.cursor_row < len(self.current_tracks):
            self.selected_track = self.current_tracks[event.cursor_row]
            if not self.player.get_state().track:
                self.query_one("#right-pane", NowPlayingCard).update_track(self.selected_track, self.player.get_state())

    @on(DataTable.RowSelected, "#track-table")
    def on_row_selected(self, event: DataTable.RowSelected) -> None:
        if 0 <= event.cursor_row < len(self.current_tracks):
            track = self.current_tracks[event.cursor_row]
            self._play_track(track, queue_source=self.current_tracks)

    @on(Input.Submitted, "#search-input")
    def on_search_submitted(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self.perform_search_bg(event.value.strip(), self.search_mode)

    @on(Input.Changed, "#local-filter-input")
    def on_local_filter_changed(self, event: Input.Changed) -> None:
        if self.active_tab == "local":
            tracks = self.library.get_tracks(query=event.value)
            self._populate_table(tracks, f"Local Library: {len(tracks)} matching MP3s")

    @on(Button.Pressed)
    def on_any_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "btn-search":
            q = self.query_one("#search-input", Input).value.strip()
            if q:
                self.perform_search_bg(q, self.search_mode)
        elif bid == "btn-download-all":
            playable = [t for t in self.current_tracks if t.item_type == "track"]
            if playable:
                added = self.downloader.enqueue_many(playable)
                self._set_status(f"Queued {added} tracks for MP3 download into {self.library.music_root}")
            else:
                cursor = self._get_cursor_track()
                if cursor and cursor.item_type in ("playlist", "album") and cursor.playlist_tag != "__MOOD_CATEGORY__":
                    self._download_playlist_bg(cursor)
                else:
                    self._set_status("Select a playlist or open tracks to download.")
        elif bid in ("btn-play-all", "btn-local-play-all"):
            playable = [t for t in self.current_tracks if t.item_type == "track"]
            if playable:
                self._play_track(playable[0], queue_source=playable)
        elif bid == "btn-rescan":
            self._set_status("Refreshing library, numbering newly found MP3s, and checking filters...")
            self.load_local_library_bg(trigger_autofilter=self.auto_filter_enabled)
        elif bid == "btn-dup-filter":
            self.action_open_dup_filter()
        elif bid == "btn-auto-filter":
            self.auto_filter_enabled = not self.auto_filter_enabled
            self.config["auto_filter"] = self.auto_filter_enabled
            self.library.save_config(self.config)
            self._update_auto_filter_btn()
            state_txt = "ON (auto-detect & ask consent)" if self.auto_filter_enabled else "OFF"
            self._set_status(f"Auto-Filter switched {state_txt}.")
            if self.auto_filter_enabled:
                self._run_autofilter_check_bg()
        elif bid == "btn-batch-toggle":
            self.action_toggle_batch_select()
        elif bid == "btn-batch-delete":
            self.action_delete_selected()
        elif bid == "btn-guest-login":
            self.action_open_login()
        elif bid.startswith("mode-"):
            mode = bid.removeprefix("mode-")
            for m in ("songs", "playlists", "albums", "videos", "charts"):
                btn = self.query_one(f"#mode-{m}", Button)
                if m == mode:
                    btn.add_class("-active")
                else:
                    btn.remove_class("-active")
            if mode == "charts":
                self.load_charts_bg()
            else:
                self.search_mode = mode
                q = self.query_one("#search-input", Input).value.strip()
                if q:
                    self.perform_search_bg(q, mode)
        elif bid.startswith("lib-"):
            sub = bid.removeprefix("lib-")
            self.library_subtab = sub
            for s in ("liked", "playlists", "history", "moods"):
                btn = self.query_one(f"#lib-{s}", Button)
                if s == sub:
                    btn.add_class("-active")
                else:
                    btn.remove_class("-active")
            self.load_yt_library_subtab_bg(sub)

    # ------------------------------------------------------------------
    # Keybind Actions
    # ------------------------------------------------------------------
    def action_switch_tab(self, tab_id: str) -> None:
        self.active_tab = tab_id
        self.query_one("#header-bar", HeaderBar).set_active_tab(tab_id)
        self._update_tab_visibility()
        if tab_id == "local":
            tracks = self.library.scan_library()
            self._populate_table(tracks, f"Local Library: {len(tracks)} numbered MP3s in {self.library.music_root}")
        elif tab_id == "library":
            self.load_yt_library_subtab_bg(self.library_subtab)
        elif tab_id == "genres":
            self._refresh_genres_sidebar()
        elif tab_id == "search" and not self.current_tracks:
            self.load_charts_bg()

    def action_focus_search(self) -> None:
        if self.active_tab == "local":
            self.query_one("#local-filter-input", Input).focus()
        else:
            if self.active_tab != "search":
                self.action_switch_tab("search")
            self.query_one("#search-input", Input).focus()

    def action_toggle_pause(self) -> None:
        state = self.player.get_state()
        if state.track is None:
            t = self._get_cursor_track()
            if t:
                self._play_track(t, queue_source=self.current_tracks)
            return
        self.player.toggle_pause()
        self._refresh_player_widgets()

    def action_prev_track(self) -> None:
        prev_t = self.player.prev_queue_track()
        if prev_t:
            self._play_track(prev_t)

    def action_next_track(self) -> None:
        next_t = self.player.next_queue_track()
        if next_t:
            self._play_track(next_t)

    def action_seek_back(self) -> None:
        self.player.seek_relative(-5.0)
        self._refresh_player_widgets()

    def action_seek_fwd(self) -> None:
        self.player.seek_relative(5.0)
        self._refresh_player_widgets()

    def action_vol_up(self) -> None:
        vol = self.player.adjust_volume(5)
        self.config["volume"] = vol
        self.library.save_config(self.config)
        self._refresh_player_widgets()

    def action_vol_down(self) -> None:
        vol = self.player.adjust_volume(-5)
        self.config["volume"] = vol
        self.library.save_config(self.config)
        self._refresh_player_widgets()

    def action_cycle_loop(self) -> None:
        mode = self.player.cycle_loop_mode()
        self.config["loop_mode"] = mode
        self.library.save_config(self.config)
        self._refresh_player_widgets()

    def action_toggle_batch_select(self) -> None:
        target = self._get_cursor_track()
        if not target or not target.is_local or not target.local_path:
            self._set_status("Batch selection [X] applies to downloaded local MP3 files.")
            return
        p = target.local_path
        if p in self.selected_local_paths:
            self.selected_local_paths.remove(p)
        else:
            self.selected_local_paths.add(p)
        count = len(self.selected_local_paths)
        self._populate_table(
            self.current_tracks,
            f"{count} track(s) selected for batch deletion (press [Del] to delete)." if count else "Batch selection cleared.",
        )

    def action_open_dup_filter(self) -> None:
        self._open_duplicate_modal(auto_triggered=False)

    def action_download_selected(self) -> None:
        target = self._get_cursor_track() or self.player.get_state().track
        if not target:
            self._set_status("Select a track or playlist first to download.")
            return
        if target.item_type in ("playlist", "album"):
            if target.playlist_tag == "__MOOD_CATEGORY__":
                self.load_mood_playlists_bg(target.playlist_id, target.title)
            else:
                self._download_playlist_bg(target)
            return

        # Pre-download check: notify user if already downloaded (exact name + playback time or video_id)
        existing = self.library.find_local_match(target.video_id, target.title, target.artist, target.duration)
        if existing and self.active_tab != "local":
            def _after_already(choice: str) -> None:
                if choice == "play":
                    self._play_track(existing)
                elif choice == "download":
                    self._proceed_download_with_playlist_prompt(target)

            self.push_screen(AlreadyDownloadedModal(target, existing), _after_already)
            return

        self._proceed_download_with_playlist_prompt(target)

    def _proceed_download_with_playlist_prompt(self, target: Track) -> None:
        playlist_peers = [
            t for t in self.current_tracks
            if t.item_type == "track"
            and (
                (target.source_playlist_id and t.source_playlist_id == target.source_playlist_id)
                or (target.playlist_tag and t.playlist_tag == target.playlist_tag)
            )
        ]
        if self.active_tab != "local" and (target.source_playlist_id or len(playlist_peers) > 1):
            pl_name = target.playlist_tag or target.album or "Playlist"
            pl_count = len(playlist_peers) if len(playlist_peers) > 1 else max(1, target.track_count)

            def _after_choice(choice: str) -> None:
                if choice == "single":
                    queued = self.downloader.enqueue(target)
                    if queued:
                        self._set_status(f"Queued song: {target.artist} - {target.title}")
                    else:
                        self._set_status(f"Already in download queue: {target.title}")
                elif choice == "playlist":
                    if len(playlist_peers) > 1:
                        added = self.downloader.enqueue_many(playlist_peers)
                        self._set_status(f"Queued full playlist '{pl_name}' ({added} tracks) for MP3 download.")
                    elif target.source_playlist_id:
                        pl_stub = Track(
                            playlist_id=target.source_playlist_id,
                            title=pl_name,
                            item_type="playlist",
                            genre=target.genre,
                        )
                        self._download_playlist_bg(pl_stub)

            self.push_screen(PlaylistDownloadChoiceModal(target, pl_name, pl_count), _after_choice)
            return

        queued = self.downloader.enqueue(target)
        if queued:
            self._set_status(f"Queued download: {target.artist} - {target.title}")
        else:
            self._set_status(f"Already in download queue: {target.title}")

    @work(thread=True)
    def _download_playlist_bg(self, pl_track: Track) -> None:
        self.call_from_thread(self._set_status, f"Fetching tracks for '{pl_track.title}'...")
        pl_title, tracks = self.yt_client.get_playlist_tracks(
            pl_track.playlist_id,
            item_type=pl_track.item_type,
            genre_hint=pl_track.genre if pl_track.genre != "Uncategorized" else "",
        )
        added = self.downloader.enqueue_many(tracks)
        self.call_from_thread(self._set_status, f"Queued {added} tracks from '{pl_title}' for MP3 download.")

    def action_delete_selected(self) -> None:
        tracks_to_delete: list[Track] = []
        if self.selected_local_paths:
            tracks_to_delete = [
                t for t in self.current_tracks
                if t.local_path and t.local_path in self.selected_local_paths and t.is_local
            ]
        if not tracks_to_delete:
            target = self._get_cursor_track() or self.player.get_state().track
            if target and target.is_local and target.local_path:
                tracks_to_delete = [target]

        if not tracks_to_delete:
            self._set_status("Select one or more local MP3 files ([X] or highlight) to delete.")
            return

        def _after_confirm(confirmed: bool) -> None:
            if not confirmed:
                return
            paths = [t.local_path for t in tracks_to_delete if t.local_path]
            for p in paths:
                self.player.release_if_playing_path(p)
                self.selected_local_paths.discard(p)
            deleted, errs = self.library.delete_tracks_batch(paths, cleanup_empty_dir=True)
            msg = f"Deleted {deleted} MP3 file(s); freed #{deleted} number slot(s) for future downloads."
            if errs:
                msg += f" ({len(errs)} error(s))"
            self._refresh_after_local_change(msg)

        self.push_screen(DeleteConfirmModal(tracks_to_delete), _after_confirm)

    def action_open_login(self) -> None:
        def _after_login(new_auth: Optional[AuthState]) -> None:
            if new_auth is None:
                return
            self.auth_state = new_auth
            if new_auth.mode == "guest":
                self.library.clear_auth_files()
            else:
                self.library.save_auth_state(new_auth)
            self.query_one("#header-bar", HeaderBar).set_auth_state(new_auth)
            self._update_tab_visibility()
            self._set_status(f"Account status updated: {new_auth.badge_text}")
            if self.active_tab == "library":
                self.load_yt_library_subtab_bg(self.library_subtab)

        self.push_screen(LoginModal(self.auth_state, self.yt_client), _after_login)

    def action_quit_app(self) -> None:
        self.downloader.stop()
        self.player.shutdown()
        self.exit()

    def on_unmount(self) -> None:
        self.downloader.stop()
        self.player.shutdown()


def main() -> int:
    env_status = run_startup_checks()
    app = RedBeatApp(env_status=env_status, show_splash=True)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
