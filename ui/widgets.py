"""Custom Textual widgets and modals for RedBeat."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, ProgressBar, Static

from core.env_check import EnvStatus
from core.models import AuthState, DownloadProgress, Track, format_duration
from core.player import PlaybackState
from ui.cover_art import get_track_cover_art


# ----------------------------------------------------------------------
# Startup 2-Second Splash Screen
# ----------------------------------------------------------------------
class SplashScreen(ModalScreen[None]):
    """2-second Crimson & Obsidian splash screen crediting Tanuj Kumar Yadav."""

    def compose(self) -> ComposeResult:
        with Vertical(id="splash-card"):
            yield Label("▶  R E D B E A T", id="splash-logo")
            yield Label("YouTube & YouTube Music Crimson Terminal Player", id="splash-sub")
            yield Label("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━", id="splash-divider")
            yield Label("Created by Dr. Tanuj Kumar Yadav", id="splash-author")
            yield Label("TKYLabs.in  ·  tkylabs.in@gmail.com", id="splash-brand")

    def on_mount(self) -> None:
        self.set_timer(2.0, self._finish_splash)

    def _finish_splash(self) -> None:
        self.dismiss(None)


# ----------------------------------------------------------------------
# Header Bar
# ----------------------------------------------------------------------
class HeaderBar(Static):
    """Top header with REDBEAT branding, navigation tabs, and auth status badge."""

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
        yield Label("▶ REDBEAT", id="brand-title")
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
                "[Enter] Play  [/] Search  [D] Download  [Del] Delete  [Ctrl+L] Account  [Ctrl+Q] Quit",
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

        title_lbl.update(track.title)
        artist_lbl.update(track.artist)

        art_key = f"{track.local_path or ''}|{track.thumbnail_url or ''}"
        if art_key != self._last_art_key:
            art_box.update(get_track_cover_art(track))
            self._last_art_key = art_key

        album_txt = track.album or "Single / YouTube"
        bitrate_txt = f"{track.bitrate_kbps} kbps" if track.bitrate_kbps else ("MP3" if track.is_local else "Best Audio")
        src_txt = "[✓ LOCAL]" if track.is_local else "[☁ STREAM]"
        backend_txt = f" ({state.backend.upper()})" if state and state.backend != "none" else ""
        lines = [
            f"Album: {album_txt}",
            f"Genre: {track.genre or 'Uncategorized'}",
            f"Audio: {bitrate_txt} {src_txt}{backend_txt}",
        ]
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
            status_lbl.update(f"{out_name[:30]}{q_suffix}")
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
    """Red-bordered confirmation modal for permanently deleting a local MP3."""

    BINDINGS = [
        ("y", "confirm_yes", "Yes"),
        ("n", "confirm_no", "No"),
        ("escape", "confirm_no", "Cancel"),
    ]

    def __init__(self, track: Track) -> None:
        super().__init__()
        self.track = track

    def compose(self) -> ComposeResult:
        fname = Path(self.track.local_path).name if self.track.local_path else f"{self.track.title}.mp3"
        with Vertical(classes="modal-card"):
            yield Label("🗑 CONFIRM PERMANENT DELETE", classes="modal-title")
            yield Label(
                f'Delete "{fname}" permanently from Desktop\\RedBeat_Music? [Y/N]',
                classes="modal-body",
            )
            yield Label(
                f"Path: {self.track.local_path or 'Unknown'}\n"
                "If currently playing, audio playback will stop cleanly first.",
                classes="modal-muted",
            )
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
                f"RedBeat detected missing components: {missing}\n\n"
                "Install them quickly on Windows 11 using PowerShell / WinGet:\n"
                "  1. FFmpeg & FFprobe:  winget install Gyan.FFmpeg\n"
                "  2. MPV Player:        winget install mpv.net   (or VLC: winget install VideoLAN.VLC)\n\n"
                "After installing, restart your terminal and launch RedBeat again.",
                classes="modal-body",
            )
            with Horizontal(classes="modal-row"):
                yield Button("Continue Anyway", id="startup-ok", classes="red-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close_modal(self) -> None:
        self.dismiss(None)
