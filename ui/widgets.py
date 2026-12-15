"""Custom Textual widgets and modals for RedBeat Elite (v2.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Label, ProgressBar, Static

from core.dedup import DuplicateCandidate, DuplicateScanResult, scan_duplicates
from core.env_check import EnvStatus
from core.models import AuthState, DownloadProgress, Track, format_duration
from core.player import PlaybackState
from ui.cover_art import get_track_cover_art


# ----------------------------------------------------------------------
# Startup 5-Second Splash Screen
# ----------------------------------------------------------------------
class SplashScreen(ModalScreen[None]):
    """5-second Crimson & Obsidian splash screen for RedBeat Elite v2.0."""

    SPLASH_SECONDS = 5.0

    def __init__(self) -> None:
        super().__init__()
        self._elapsed = 0.0

    def compose(self) -> ComposeResult:
        with Vertical(id="splash-card"):
            yield Label("▶  R E D B E A T   E L I T E", id="splash-logo")
            yield Label("Version 2.0  ·  Crimson & Obsidian Audio Suite", id="splash-sub")
            yield Label("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━", id="splash-divider")
            yield Label("Created by Dr. Tanuj Kumar Yadav", id="splash-author")
            yield Label("TKYLabs.in  ·  tkylabs.in@gmail.com", id="splash-brand")
            yield ProgressBar(total=100, show_eta=False, id="splash-progress")
            yield Label("Initializing RedBeat Elite... (5s)", id="splash-timer")

    def on_mount(self) -> None:
        self.set_interval(0.1, self._tick_splash)
        self.set_timer(self.SPLASH_SECONDS, self._finish_splash)

    def _tick_splash(self) -> None:
        self._elapsed = min(self.SPLASH_SECONDS, self._elapsed + 0.1)
        pct = min(100.0, (self._elapsed / self.SPLASH_SECONDS) * 100.0)
        rem = max(0.0, self.SPLASH_SECONDS - self._elapsed)
        try:
            self.query_one("#splash-progress", ProgressBar).update(progress=pct)
            self.query_one("#splash-timer", Label).update(f"Starting RedBeat Elite... {rem:.1f}s")
        except Exception:
            pass

    def _finish_splash(self) -> None:
        self.dismiss(None)


# ----------------------------------------------------------------------
# Header Bar
# ----------------------------------------------------------------------
class HeaderBar(Static):
    """Top header with REDBEAT ELITE branding, navigation tabs, and auth status badge."""

    class TabSelected(Message):
        def __init__(self, tab_id: str) -> None:
            self.tab_id = tab_id
            super().__init__()

    class AuthClicked(Message):
        pass

    TABS = [
        ("search", "[1] Search"),
        ("library", "[2] YT Library"),
        ("local", "[3] Local MP3s"),
        ("genres", "[4] Genres"),
    ]

    def compose(self) -> ComposeResult:
        yield Label("▶ REDBEAT ELITE", id="brand-title")
        with Horizontal(id="nav-tabs"):
            for tid, label in self.TABS:
                cls = "nav-tab -active" if tid == "search" else "nav-tab"
                yield Button(label, id=f"tab-{tid}", classes=cls)
        yield Button("🔑 [GUEST]", id="auth-badge-btn")

    def set_active_tab(self, tab_id: str) -> None:
        for tid, _ in self.TABS:
            btn = self.query_one(f"#tab-{tid}", Button)
            if tid == tab_id:
                btn.add_class("-active")
            else:
                btn.remove_class("-active")

    def set_auth_state(self, auth: AuthState) -> None:
        btn = self.query_one("#auth-badge-btn", Button)
        if not auth.is_authenticated:
            btn.label = "🔑 [GUEST]"
            btn.remove_class("-logged-in")
        else:
            short_name = (auth.account_name or auth.browser.title() or "YT")[:14]
            btn.label = f"🔑 [{short_name}]"
            btn.add_class("-logged-in")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("tab-"):
            self.post_message(self.TabSelected(bid.removeprefix("tab-")))
        elif bid == "auth-badge-btn":
            self.post_message(self.AuthClicked())


# ----------------------------------------------------------------------
# Interactive Seek Bar
# ----------------------------------------------------------------------
class SeekBar(Static):
    """Clickable crimson playback progress bar: ━━━━━━━━●──────."""

    class SeekRequested(Message):
        def __init__(self, percent: float) -> None:
            self.percent = percent
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._ratio = 0.0

    def set_progress(self, position: float, duration: float) -> None:
        ratio = (position / duration) if duration > 0 else 0.0
        self._ratio = max(0.0, min(1.0, ratio))
        self.refresh()

    def render(self) -> Text:
        width = max(10, self.size.width or 30)
        knob_idx = min(width - 1, max(0, int(round(self._ratio * (width - 1)))))
        bar = Text()
        if knob_idx > 0:
            bar.append("━" * knob_idx, style=Style(color="#FF1E27", bold=True))
        bar.append("●", style=Style(color="#F5F5F5", bold=True))
        remaining = width - knob_idx - 1
        if remaining > 0:
            bar.append("─" * remaining, style=Style(color="#3A3A3A"))
        return bar

    def on_click(self, event: events.Click) -> None:
        width = max(1, self.size.width)
        pct = max(0.0, min(1.0, event.x / width))
        self.post_message(self.SeekRequested(pct))


# ----------------------------------------------------------------------
# Bottom Persistent Player Bar & Watermark Footer
# ----------------------------------------------------------------------
class PlayerBar(Static):
    """Persistent bottom transport & seek bar."""

    class ControlAction(Message):
        def __init__(self, action: str) -> None:
            self.action = action
            super().__init__()

    def compose(self) -> ComposeResult:
        with Horizontal(id="seek-row"):
            yield Label("00:00", id="time-elapsed")
            yield SeekBar(id="seek-bar")
            yield Label("00:00", id="time-total")
        with Horizontal(id="controls-row"):
            yield Button("⏮ Prev(P)", id="ctrl-prev", classes="ctrl-btn")
            yield Button("▶ Play(Spc)", id="ctrl-play", classes="ctrl-btn -primary")
            yield Button("⏭ Next(N)", id="ctrl-next", classes="ctrl-btn")
            yield Button("⬇ MP3(D)", id="ctrl-dl", classes="ctrl-btn")
            yield Button("🗑 Del", id="ctrl-del", classes="ctrl-btn -danger")
            yield Button("🔁 Off(L)", id="ctrl-loop", classes="ctrl-btn")
            yield Button("🔊-", id="ctrl-voldown", classes="ctrl-btn -vol")
            yield Label("85%", id="vol-readout")
            yield Button("+", id="ctrl-volup", classes="ctrl-btn -vol")

    def update_state(self, state: PlaybackState) -> None:
        self.query_one("#time-elapsed", Label).update(format_duration(state.position))
        self.query_one("#time-total", Label).update(format_duration(state.duration))
        self.query_one("#seek-bar", SeekBar).set_progress(state.position, state.duration)

        play_btn = self.query_one("#ctrl-play", Button)
        if state.is_loading:
            play_btn.label = "⏳ Load..."
        elif state.is_playing:
            play_btn.label = "⏸ Pause(Spc)"
        else:
            play_btn.label = "▶ Play(Spc)"

        loop_btn = self.query_one("#ctrl-loop", Button)
        loop_labels = {"off": "Off", "all": "All", "one": "One"}
        loop_btn.label = f"🔁 {loop_labels.get(state.loop_mode, 'Off')}(L)"

        self.query_one("#vol-readout", Label).update(f"{state.volume}%")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        mapping = {
            "ctrl-prev": "prev",
            "ctrl-play": "toggle_pause",
            "ctrl-next": "next",
            "ctrl-dl": "download",
            "ctrl-del": "delete",
            "ctrl-loop": "loop",
            "ctrl-voldown": "vol_down",
            "ctrl-volup": "vol_up",
        }
        if bid in mapping:
            self.post_message(self.ControlAction(mapping[bid]))


class BottomWatermarkBar(Static):
    """Bottom status strip with shortcut hints on the left and TKYLabs.in watermark at bottom-right."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="bottom-strip"):
            yield Label(
                "[Enter] Play  [/] Search  [D] MP3  [X] Select  [F] Dup/Wave  [Del] Delete  [Ctrl+L] Account",
                id="shortcut-hints",
            )
            yield Label("TKYLabs.in", id="watermark-label")


# ----------------------------------------------------------------------
# Right Pane: Now Playing & Cover Art Card
# ----------------------------------------------------------------------
class NowPlayingCard(Static):
    """Right-hand card showing 24-bit Unicode cover art, metadata, and live download progress."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._last_art_key: str = ""

    def compose(self) -> ComposeResult:
        yield Label("● NOW PLAYING", id="np-header")
        yield Static("", id="cover-art-box")
        yield Label("No track selected", id="np-title")
        yield Label("Select a song & press Enter", id="np-artist")
        yield Label("Genre: —\nSource: Ready", id="np-meta")
        with Vertical(id="download-box"):
            yield Label("⬇ DOWNLOAD QUEUE (Idle)", id="dl-title")
            yield ProgressBar(total=100, show_eta=False, id="dl-progress")
            yield Label("Press [D] to download MP3", id="dl-status")

    def on_mount(self) -> None:
        self.query_one("#cover-art-box", Static).update(get_track_cover_art(None))

    def update_track(self, track: Optional[Track], state: Optional[PlaybackState] = None) -> None:
        header = self.query_one("#np-header", Label)
        title_lbl = self.query_one("#np-title", Label)
        artist_lbl = self.query_one("#np-artist", Label)
        meta_lbl = self.query_one("#np-meta", Label)
        art_box = self.query_one("#cover-art-box", Static)

        if track is None:
            header.update("● NOW PLAYING")
            title_lbl.update("No track selected")
            artist_lbl.update("Search or choose a local MP3")
            meta_lbl.update("Genre: —\nSource: Idle")
            if self._last_art_key != "NONE":
                art_box.update(get_track_cover_art(None))
                self._last_art_key = "NONE"
            return

        if state and state.is_loading:
            header.update("◌ BUFFERING STREAM...")
        elif state and state.is_playing:
            header.update("▶ NOW PLAYING")
        elif state and state.is_paused:
            header.update("⏸ PAUSED")
        else:
            header.update("● SELECTED TRACK")

        num_prefix = f"{track.number_str} · " if track.track_index > 0 else ""
        title_lbl.update(f"{num_prefix}{track.title}")
        artist_lbl.update(track.artist)

        art_key = f"{track.local_path or ''}|{track.thumbnail_url or ''}"
        if art_key != self._last_art_key:
            art_box.update(get_track_cover_art(track))
            self._last_art_key = art_key

        album_txt = track.album or "Single / YouTube"
        bitrate_txt = f"{track.bitrate_kbps} kbps" if track.bitrate_kbps else ("MP3" if track.is_local else "Best Audio")
        src_txt = f"[✓ #{track.track_index}]" if (track.is_local and track.track_index > 0) else ("[✓ LOCAL]" if track.is_local else "[☁ STREAM]")
        backend_txt = f" ({state.backend.upper()})" if state and state.backend != "none" else ""
        lines = [
            f"Album: {album_txt}",
            f"Genre: {track.genre or 'Uncategorized'}",
            f"Audio: {bitrate_txt} {src_txt}{backend_txt}",
        ]
        if track.downloaded_at:
            lines.append(f"Added: {track.downloaded_at}")
        if track.playlist_tag:
            lines.append(f"List:  {track.playlist_tag}")
        if track.release_year:
            lines.append(f"Year:  {track.release_year}")
        if state and state.error:
            lines.append(f"Error: {state.error}")
        meta_lbl.update("\n".join(lines))

    def update_download(self, progress: Optional[DownloadProgress], pending_count: int = 0) -> None:
        box = self.query_one("#download-box", Vertical)
        title_lbl = self.query_one("#dl-title", Label)
        bar = self.query_one("#dl-progress", ProgressBar)
        status_lbl = self.query_one("#dl-status", Label)

        if progress is None:
            box.remove_class("-active")
            title_lbl.update("⬇ DOWNLOAD QUEUE (Idle)")
            bar.update(progress=0)
            status_lbl.update("Press [D] to download MP3")
            return

        if progress.error:
            box.remove_class("-active")
            title_lbl.update("✖ DOWNLOAD ERROR")
            bar.update(progress=0)
            status_lbl.update(f"{progress.title[:26]}: {progress.error[:56]}")
            return

        q_suffix = f" (+{pending_count - 1} queued)" if pending_count > 1 else ""
        if progress.done:
            box.remove_class("-active")
            title_lbl.update(f"✓ SAVED TO {progress.genre.upper()}")
            bar.update(progress=100)
            out_name = Path(progress.output_path).name if progress.output_path else progress.title
            status_lbl.update(f"{progress.stage} · {out_name[:26]}{q_suffix}")
            return

        box.add_class("-active")
        title_lbl.update(f"⬇ DOWNLOADING{q_suffix}")
        bar.update(progress=progress.percent)
        speed_txt = f"{progress.speed_mb_s:.2f} MB/s" if progress.speed_mb_s > 0 else ""
        eta_txt = f"ETA {progress.eta_seconds}s" if progress.eta_seconds is not None else ""
        details = " · ".join(x for x in (f"{progress.percent:.1f}%", speed_txt, eta_txt) if x)
        status_lbl.update(f"{progress.title[:28]}\n{progress.stage}\n{details}")


# ----------------------------------------------------------------------
# Modals
# ----------------------------------------------------------------------
class AlreadyDownloadedModal(ModalScreen[str]):
    """Notify user when a song is already downloaded (exact name + time / video_id)."""

    BINDINGS = [
        ("1", "play_existing", "Play Existing"),
        ("2", "download_again", "Download Again"),
        ("escape", "cancel", "Cancel"),
    ]

    def __init__(self, target: Track, existing: Track) -> None:
        super().__init__()
        self.target = target
        self.existing = existing

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Label("✓ SONG ALREADY DOWNLOADED", classes="modal-title")
            yield Label(
                f"Match found in your library as {self.existing.number_str}:\n"
                f"  Title:  {self.existing.artist} - {self.existing.title}\n"
                f"  Time:   {self.existing.duration_str}   Genre: {self.existing.genre}\n"
                f"  Added:  {self.existing.downloaded_at or 'Indexed'}",
                classes="modal-body",
            )
            yield Label(f"File: {self.existing.local_path}", classes="modal-muted")
            with Horizontal(classes="modal-row"):
                yield Button("[1] Play Existing", id="ad-play", classes="red-btn")
                yield Button("[2] Download Anyway", id="ad-dl", classes="secondary-btn")
                yield Button("[Esc] Cancel", id="ad-cancel", classes="secondary-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "ad-play":
            self.dismiss("play")
        elif bid == "ad-dl":
            self.dismiss("download")
        else:
            self.dismiss("cancel")

    def action_play_existing(self) -> None:
        self.dismiss("play")

    def action_download_again(self) -> None:
        self.dismiss("download")

    def action_cancel(self) -> None:
        self.dismiss("cancel")


class DuplicateManagerModal(ModalScreen[list[str]]):
    """Interactive Duplicate & Sound-Wave Filter Manager with multi-select batch deletion."""

    BINDINGS = [
        ("space", "toggle_current", "Toggle"),
        ("a", "select_all", "Select All"),
        ("c", "clear_all", "Clear All"),
        ("escape", "cancel", "Close"),
    ]

    def __init__(
        self,
        tracks: list[Track],
        library,
        initial_mode: str = "both",
        auto_triggered: bool = False,
    ) -> None:
        super().__init__()
        self.tracks = tracks
        self.library = library
        self.scan_mode = initial_mode
        self.auto_triggered = auto_triggered
        self.candidates: list[DuplicateCandidate] = []
        self.selected_paths: set[str] = set()

    def compose(self) -> ComposeResult:
        title = "🛡 AUTO-FILTER CONSENT — DUPLICATES DETECTED" if self.auto_triggered else "🎛 DUPLICATE & SOUND WAVE FILTER"
        subtitle = (
            "Auto-Filter scanned Name + Playback Time & Sound Waves and pre-selected duplicates.\n"
            "Review or toggle items below, then confirm batch deletion (freed #numbers will be reused)."
            if self.auto_triggered
            else "Scan your Desktop library by Exact Name + Playback Time and/or Audio Sound Wave fingerprint."
        )
        with Vertical(classes="modal-card -wide"):
            yield Label(title, classes="modal-title")
            yield Label(subtitle, classes="modal-muted")
            with Horizontal(classes="subtab-row"):
                yield Button("Name + Time", id="dup-mode-name_time", classes="pill-btn")
                yield Button("Sound Wave", id="dup-mode-waveform", classes="pill-btn")
                yield Button("Both (Recommended)", id="dup-mode-both", classes="pill-btn -active")
                yield Button("↻ Rescan Now", id="dup-rescan", classes="pill-btn")
            yield Label("Scanning library...", id="dup-status-lbl")
            yield DataTable(id="dup-table", cursor_type="row", zebra_stripes=True)
            with Horizontal(classes="modal-row"):
                yield Button("[A] Select All", id="dup-select-all", classes="secondary-btn")
                yield Button("[C] Clear", id="dup-clear-all", classes="secondary-btn")
                yield Button("🗑 Delete Selected (0)", id="dup-delete-selected", classes="red-btn")
                yield Button("[Esc] Cancel", id="dup-cancel", classes="secondary-btn")

    def on_mount(self) -> None:
        table = self.query_one("#dup-table", DataTable)
        table.add_columns("Sel", "#", "Duplicate Track", "Time", "Date", "Match Reason", "Kept")
        self._set_mode_buttons(self.scan_mode)
        self._run_scan_bg(self.scan_mode)

    def _set_mode_buttons(self, mode: str) -> None:
        self.scan_mode = mode
        for m in ("name_time", "waveform", "both"):
            btn = self.query_one(f"#dup-mode-{m}", Button)
            if m == mode:
                btn.add_class("-active")
            else:
                btn.remove_class("-active")

    def _run_scan_bg(self, mode: str) -> None:
        self.query_one("#dup-status-lbl", Label).update(f"Scanning {len(self.tracks)} tracks ({mode})...")
        self.run_worker(lambda: self._scan_worker(mode), thread=True)

    def _scan_worker(self, mode: str) -> None:
        result: DuplicateScanResult = scan_duplicates(
            self.tracks,
            mode=mode,
            library_updater=lambda t: self.library.upsert_track(t),
        )
        self.app.call_from_thread(self._apply_scan_result, result)

    def _apply_scan_result(self, result: DuplicateScanResult) -> None:
        self.candidates = result.candidates
        self.selected_paths = {
            c.track.local_path for c in self.candidates if c.track.local_path
        }
        self._refresh_table()
        if not self.candidates:
            self.query_one("#dup-status-lbl", Label).update(
                f"✓ Scanned {result.scanned_count} MP3s — Zero duplicates found!"
            )
        else:
            self.query_one("#dup-status-lbl", Label).update(
                f"Found {len(self.candidates)} duplicate(s) across {result.scanned_count} MP3s. "
                "Press [Space] or click rows to toggle selection."
            )

    def _refresh_table(self) -> None:
        table = self.query_one("#dup-table", DataTable)
        cur_row = table.cursor_row
        table.clear()
        for idx, cand in enumerate(self.candidates):
            p = cand.track.local_path or ""
            checked = "[✓]" if p in self.selected_paths else "[ ]"
            title_txt = f"{cand.track.artist[:14]} - {cand.track.title[:22]}"
            keep_txt = cand.keep_track.number_str
            table.add_row(
                checked,
                cand.track.number_str,
                title_txt,
                cand.track.duration_str,
                cand.track.downloaded_date_short,
                cand.reason[:24],
                keep_txt,
                key=str(idx),
            )
        if self.candidates and 0 <= cur_row < len(self.candidates):
            table.move_cursor(row=cur_row)
        del_btn = self.query_one("#dup-delete-selected", Button)
        del_btn.label = f"🗑 Delete Selected ({len(self.selected_paths)})"

    @on(DataTable.RowSelected, "#dup-table")
    def on_dup_row_selected(self, event: DataTable.RowSelected) -> None:
        self._toggle_index(event.cursor_row)

    def _toggle_index(self, row_idx: int) -> None:
        if 0 <= row_idx < len(self.candidates):
            p = self.candidates[row_idx].track.local_path
            if not p:
                return
            if p in self.selected_paths:
                self.selected_paths.remove(p)
            else:
                self.selected_paths.add(p)
            self._refresh_table()

    def action_toggle_current(self) -> None:
        table = self.query_one("#dup-table", DataTable)
        self._toggle_index(table.cursor_row)

    def action_select_all(self) -> None:
        self.selected_paths = {c.track.local_path for c in self.candidates if c.track.local_path}
        self._refresh_table()

    def action_clear_all(self) -> None:
        self.selected_paths.clear()
        self._refresh_table()

    def action_cancel(self) -> None:
        self.dismiss([])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("dup-mode-"):
            mode = bid.removeprefix("dup-mode-")
            self._set_mode_buttons(mode)
            self._run_scan_bg(mode)
        elif bid == "dup-rescan":
            self._run_scan_bg(self.scan_mode)
        elif bid == "dup-select-all":
            self.action_select_all()
        elif bid == "dup-clear-all":
            self.action_clear_all()
        elif bid == "dup-delete-selected":
            self.dismiss(sorted(self.selected_paths))
        elif bid == "dup-cancel":
            self.dismiss([])


class PlaylistDownloadChoiceModal(ModalScreen[str]):
    """Ask user whether to download only the selected song or the full playlist."""

    BINDINGS = [
        ("1", "choose_single", "Single Song"),
        ("s", "choose_single", "Single Song"),
        ("2", "choose_playlist", "Full Playlist"),
        ("p", "choose_playlist", "Full Playlist"),
        ("escape", "cancel", "Cancel"),
    ]

    def __init__(self, track: Track, playlist_name: str, playlist_count: int) -> None:
        super().__init__()
        self.track = track
        self.playlist_name = playlist_name
        self.playlist_count = playlist_count

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Label("⬇ DOWNLOAD SONG OR FULL PLAYLIST?", classes="modal-title")
            yield Label(
                f"Selected Song: {self.track.artist} - {self.track.title}\n"
                f"From Playlist: {self.playlist_name} ({self.playlist_count} tracks)",
                classes="modal-body",
            )
            yield Label(
                "Would you like to download just this track or the entire playlist at once?",
                classes="modal-muted",
            )
            with Horizontal(classes="modal-row"):
                yield Button("[1] This Song Only", id="dl-single", classes="red-btn")
                yield Button(f"[2] Full Playlist ({self.playlist_count})", id="dl-full-pl", classes="secondary-btn")
                yield Button("[Esc] Cancel", id="dl-cancel", classes="secondary-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "dl-single":
            self.dismiss("single")
        elif bid == "dl-full-pl":
            self.dismiss("playlist")
        else:
            self.dismiss("cancel")

    def action_choose_single(self) -> None:
        self.dismiss("single")

    def action_choose_playlist(self) -> None:
        self.dismiss("playlist")

    def action_cancel(self) -> None:
        self.dismiss("cancel")


class LoginModal(ModalScreen[Optional[AuthState]]):
    """Optional YouTube / YouTube Music login modal (Browser Cookies, headers_auth.json, or Guest)."""

    BINDINGS = [("escape", "cancel", "Close")]

    def __init__(self, current_auth: AuthState, yt_client) -> None:
        super().__init__()
        self.current_auth = current_auth
        self.yt_client = yt_client

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Label("🔑 YOUTUBE / YOUTUBE MUSIC ACCOUNT (OPTIONAL)", classes="modal-title")
            yield Label(
                f"Current Status: {self.current_auth.badge_text}\n"
                "Guest Mode works for search, charts, streaming, and MP3 downloads.\n"
                "Sign in to unlock Liked Songs, Saved Playlists, and Listen History.",
                classes="modal-muted",
            )
            yield Label("1) One-Click Browser Cookie Extraction (sign into music.youtube.com first):", classes="modal-body")
            with Horizontal(classes="modal-row"):
                yield Button("Chrome", id="browser-chrome", classes="secondary-btn")
                yield Button("Brave", id="browser-brave", classes="secondary-btn")
                yield Button("Edge", id="browser-edge", classes="secondary-btn")
                yield Button("Firefox", id="browser-firefox", classes="secondary-btn")

            yield Label("2) Or import ytmusicapi headers_auth.json / oauth.json path or paste Cookie headers:", classes="modal-body")
            with Horizontal(classes="modal-row"):
                yield Input(
                    placeholder=r"C:\path\to\headers_auth.json (or paste Cookie/HTTP headers)",
                    id="headers-input",
                    classes="search-input",
                )
                yield Button("Import", id="import-headers-btn", classes="red-btn")

            yield Label("", id="login-status-msg")
            with Horizontal(classes="modal-row"):
                yield Button("Logout / Switch to Guest", id="logout-guest-btn", classes="secondary-btn")
                yield Button("Close (Esc)", id="close-login-btn", classes="red-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        status = self.query_one("#login-status-msg", Label)

        if bid == "close-login-btn":
            self.dismiss(None)
            return

        if bid == "logout-guest-btn":
            new_auth = self.yt_client.logout()
            self.dismiss(new_auth)
            return

        if bid.startswith("browser-"):
            browser = bid.removeprefix("browser-")
            status.update(f"Extracting YouTube cookies from {browser.title()}...")
            self.run_worker(lambda: self._do_browser_login(browser), thread=True)
            return

        if bid == "import-headers-btn":
            raw = self.query_one("#headers-input", Input).value
            status.update("Validating YouTube Music credentials...")
            self.run_worker(lambda: self._do_headers_login(raw), thread=True)

    def _do_browser_login(self, browser: str) -> None:
        ok, msg, auth = self.yt_client.login_with_browser_cookies(browser)
        self.app.call_from_thread(self._handle_auth_result, ok, msg, auth)

    def _do_headers_login(self, raw: str) -> None:
        ok, msg, auth = self.yt_client.login_with_headers_or_oauth(raw)
        self.app.call_from_thread(self._handle_auth_result, ok, msg, auth)

    def _handle_auth_result(self, ok: bool, msg: str, auth: AuthState) -> None:
        status = self.query_one("#login-status-msg", Label)
        status.update(msg)
        if ok:
            self.dismiss(auth)

    def action_cancel(self) -> None:
        self.dismiss(None)


class DeleteConfirmModal(ModalScreen[bool]):
    """Red-bordered confirmation modal for permanently deleting one or multiple local MP3s."""

    BINDINGS = [
        ("y", "confirm_yes", "Yes"),
        ("n", "confirm_no", "No"),
        ("escape", "confirm_no", "Cancel"),
    ]

    def __init__(self, tracks: list[Track]) -> None:
        super().__init__()
        self.tracks = tracks

    def compose(self) -> ComposeResult:
        if len(self.tracks) == 1:
            t = self.tracks[0]
            fname = Path(t.local_path).name if t.local_path else f"{t.title}.mp3"
            prompt_txt = f'Delete {t.number_str} "{fname}" permanently from RedBeat_Music? [Y/N]'
            detail_txt = (
                f"Path: {t.local_path or 'Unknown'}\n"
                "Its #number will be freed and reused for the next downloaded song."
            )
        else:
            nums = ", ".join(t.number_str for t in self.tracks[:8])
            more = f" (+{len(self.tracks) - 8} more)" if len(self.tracks) > 8 else ""
            prompt_txt = f"Delete {len(self.tracks)} selected MP3 files permanently from RedBeat_Music? [Y/N]"
            detail_txt = (
                f"Selected: {nums}{more}\n"
                "All freed #numbers will be reused for future downloads."
            )

        with Vertical(classes="modal-card"):
            yield Label("🗑 CONFIRM PERMANENT DELETE", classes="modal-title")
            yield Label(prompt_txt, classes="modal-body")
            yield Label(detail_txt, classes="modal-muted")
            with Horizontal(classes="modal-row"):
                yield Button("[Y] Yes, Delete Permanently", id="del-yes", classes="red-btn")
                yield Button("[N] Cancel", id="del-no", classes="secondary-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "del-yes":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_confirm_yes(self) -> None:
        self.dismiss(True)

    def action_confirm_no(self) -> None:
        self.dismiss(False)


class StartupCheckModal(ModalScreen[None]):
    """Actionable setup prompt when ffmpeg/ffprobe or audio engine is missing."""

    BINDINGS = [("escape", "close_modal", "Continue"), ("enter", "close_modal", "Continue")]

    def __init__(self, env_status: EnvStatus) -> None:
        super().__init__()
        self.env_status = env_status

    def compose(self) -> ComposeResult:
        missing = ", ".join(self.env_status.missing_critical)
        with Vertical(classes="modal-card"):
            yield Label("⚠ MISSING SYSTEM DEPENDENCIES", classes="modal-title")
            yield Label(
                f"RedBeat Elite detected missing components: {missing}\n\n"
                "Quick Install Commands:\n"
                "  • Windows: winget install Gyan.FFmpeg  &  winget install mpv.net\n"
                "  • macOS:   brew install ffmpeg mpv\n"
                "  • Linux:   sudo apt install ffmpeg mpv\n\n"
                "Restart your terminal after installing and launch RedBeat Elite again.",
                classes="modal-body",
            )
            with Horizontal(classes="modal-row"):
                yield Button("Continue Anyway", id="startup-ok", classes="red-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close_modal(self) -> None:
        self.dismiss(None)
