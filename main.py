"""RedBeat (ytm-red-tui) — Standalone Crimson & Obsidian YouTube Music TUI."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, ListItem, ListView

from core.downloader import Downloader
from core.env_check import EnvStatus, run_startup_checks
from core.library import LocalLibrary
from core.models import AuthState, DownloadProgress, PlaylistInfo, Track
from core.player import AudioPlayer
from core.youtube_client import YouTubeClient
from ui.widgets import (
    BottomWatermarkBar,
    DeleteConfirmModal,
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
    """RedBeat — Search, stream, download, organize, and play YouTube Music as tagged MP3s."""

    TITLE = "RedBeat"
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
        self.last_progress: Optional[DownloadProgress] = None
        self.mood_categories: dict[str, list[PlaylistInfo]] = {}
        self.genre_sidebar_items: list[tuple[str, object]] = []  # ("local_genre"|"local_pl"|"yt_mood"|"yt_playlist", payload)

    # ------------------------------------------------------------------
    # Compose Layout
    # ------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield HeaderBar(id="header-bar")
        with Horizontal(id="workspace"):
            with Vertical(id="left-pane"):
                # --- Search / Filter Toolbar ---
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

                with Horizontal(id="local-toolbar", classes="toolbar-row"):
                    yield Input(
                        placeholder="Filter local MP3s by title, artist, album, or genre...",
                        id="local-filter-input",
                        classes="search-input",
                    )
                    yield Button("↻ Rescan", id="btn-rescan", classes="secondary-btn")
                    yield Button("▶ Play All", id="btn-local-play-all", classes="red-btn")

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
        table.add_columns(" ", "Title", "Artist", "Time", "Genre", "Status")

        self._update_tab_visibility()
        self.query_one("#player-bar", PlayerBar).update_state(self.player.get_state())

        # Start periodic playback timer (every 0.35s)
        self.set_interval(0.35, self._poll_playback)

        # Flash 2-second developer splash screen before starting main workspace
        if self.show_splash:
            self.push_screen(SplashScreen(), lambda _: self._check_startup_warnings())
        else:
            self._check_startup_warnings()

        # Initial background scans & charts
        self.load_local_library_bg()
        self.load_charts_bg()
        self.load_mood_categories_bg()

    def _check_startup_warnings(self) -> None:
        if self.env_status.missing_critical:
            self.push_screen(StartupCheckModal(self.env_status))

    def on_resize(self) -> None:
        if self.current_tracks:
            self._populate_table(self.current_tracks)

    def _update_tab_visibility(self) -> None:
        is_search = self.active_tab == "search"
        is_library = self.active_tab == "library"
        is_local = self.active_tab == "local"
        is_genres = self.active_tab == "genres"

        self.query_one("#search-toolbar").display = is_search
        self.query_one("#search-modes").display = is_search
        self.query_one("#library-subtabs").display = is_library
        self.query_one("#local-toolbar").display = is_local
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
        title_max = 18 if term_w < 92 else (28 if term_w < 115 else 38)
        artist_max = 14 if term_w < 92 else (18 if term_w < 115 else 24)
        genre_max = 11 if term_w < 92 else 16

        for idx, t in enumerate(tracks):
            genre_col = (t.genre or "Uncategorized")[:genre_max]
            title_col = t.title[:title_max] + ("…" if len(t.title) > title_max else "")
            artist_col = t.artist[:artist_max] + ("…" if len(t.artist) > artist_max else "")
            table.add_row(
                t.display_icon,
                title_col,
                artist_col,
                t.duration_str,
                genre_col,
                t.status_badge,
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
    # Background Data Loaders
    # ------------------------------------------------------------------
    @work(thread=True)
    def load_local_library_bg(self) -> None:
        tracks = self.library.scan_library()
        if self.active_tab == "local":
            self.call_from_thread(
                self._populate_table,
                tracks,
                f"Local Library: {len(tracks)} MP3s in {self.library.music_root}",
            )
        elif self.active_tab == "genres":
            self.call_from_thread(self._refresh_genres_sidebar)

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
                f"{pl_title}: {len(tracks)} tracks — Press Enter to play or [⬇ All] to download playlist",
            )
        except Exception as exc:
            self.call_from_thread(self._set_status, f"Could not load playlist: {exc}")

    @work(thread=True)
    def load_yt_library_subtab_bg(self, subtab: str) -> None:
        if subtab == "moods":
            cats = self.mood_categories or self.yt_client.get_mood_categories()
            self.mood_categories = cats
            # Flatten mood categories into selectable playlist-like rows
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
                        )
                    )
            # Tag params so clicking loads mood playlists
            for t in items:
                t.playlist_tag = "__MOOD_CATEGORY__"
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
                lv.append(ListItem(Label(f"🎭 {p.title[:24]}")))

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
            self._set_status(f"▶ Playing local MP3: {track.artist} - {track.title}")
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
        self._set_status(f"✓ Downloaded MP3 to {saved_track.genre}: {Path(saved_track.local_path or '').name}")
        if self.active_tab == "local":
            q = self.query_one("#local-filter-input", Input).value
            tracks = self.library.get_tracks(query=q)
            self._populate_table(tracks)
        else:
            # Refresh [✓ MP3] badge in current table
            for t in self.current_tracks:
                if t.video_id and t.video_id == saved_track.video_id:
                    t.local_path = saved_track.local_path
                    t.bitrate_kbps = saved_track.bitrate_kbps
            self._populate_table(self.current_tracks)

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
            self.load_local_library_bg()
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
            self._populate_table(tracks, f"Local Library: {len(tracks)} MP3s in {self.library.music_root}")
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

        # If this song belongs to an online playlist/album, ask whether to download it alone or the full playlist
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
        target = self._get_cursor_track() or self.player.get_state().track
        if not target or not target.is_local or not target.local_path:
            self._set_status("Only downloaded local MP3 files can be deleted.")
            return

        def _after_confirm(confirmed: bool) -> None:
            if not confirmed or not target.local_path:
                return
            self.player.release_if_playing_path(target.local_path)
            ok, msg = self.library.delete_track(target.local_path, cleanup_empty_dir=True)
            self._set_status(msg)
            if ok:
                # Clear local_path from current view or rescan local tab
                if self.active_tab == "local":
                    q = self.query_one("#local-filter-input", Input).value
                    self._populate_table(self.library.get_tracks(query=q), msg)
                elif self.active_tab == "genres":
                    self._refresh_genres_sidebar()
                else:
                    for t in self.current_tracks:
                        if t.local_path == target.local_path:
                            t.local_path = None
                            t.bitrate_kbps = 0
                    self._populate_table(self.current_tracks, msg)
                self._refresh_player_widgets()

        self.push_screen(DeleteConfirmModal(target), _after_confirm)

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
    app = RedBeatApp(env_status=env_status)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
