"""Startup environment checks for RedBeat (directories, ffmpeg, ffprobe, audio backends, UTF-8)."""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from core.models import get_app_data_dir, get_music_root


@dataclass
class EnvStatus:
    """Result of startup dependency & directory verification."""

    music_root: Path
    app_data_dir: Path
    ffmpeg_path: Optional[str] = None
    ffprobe_path: Optional[str] = None
    ffplay_path: Optional[str] = None
    mpv_available: bool = False
    vlc_available: bool = False
    vlc_dir: Optional[str] = None
    missing_critical: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_ffmpeg(self) -> bool:
        return bool(self.ffmpeg_path and self.ffprobe_path)

    @property
    def has_audio_backend(self) -> bool:
        return bool(self.mpv_available or self.vlc_available or self.ffplay_path)

    @property
    def preferred_backend(self) -> str:
        if self.mpv_available:
            return "mpv"
        if self.vlc_available:
            return "vlc"
        if self.ffplay_path:
            return "ffplay"
        return "none"


def configure_windows_console() -> None:
    """Ensure Windows Terminal, PowerShell, and cmd.exe render UTF-8 and ANSI cleanly."""
    if sys.platform != "win32":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        # Set console input/output code page to UTF-8 (65001)
        kernel32.SetConsoleOutputCP(65001)
        kernel32.SetConsoleCP(65001)
    except Exception:
        pass
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _find_binary(name: str, extra_dirs: list[Path]) -> Optional[str]:
    """Find an executable in PATH or known Windows installation directories."""
    found = shutil.which(name)
    if found:
        return found
    exe = f"{name}.exe" if sys.platform == "win32" and not name.endswith(".exe") else name
    for directory in extra_dirs:
        candidate = directory / exe
        if candidate.is_file():
            os.environ["PATH"] = f"{directory}{os.pathsep}{os.environ.get('PATH', '')}"
            return str(candidate)
    return None


def _discover_winget_ffmpeg_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if winget_root.is_dir():
                for pkg in winget_root.glob("*FFmpeg*"):
                    for bin_dir in pkg.rglob("bin"):
                        if (bin_dir / "ffmpeg.exe").is_file():
                            dirs.append(bin_dir)
        for common in (
            Path("C:/ffmpeg/bin"),
            Path("C:/Program Files/ffmpeg/bin"),
            Path.home() / "scoop" / "shims",
            Path("C:/ProgramData/chocolatey/bin"),
        ):
            if common.is_dir():
                dirs.append(common)
    elif sys.platform == "darwin":
        for common in (Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
            if common.is_dir():
                dirs.append(common)
    else:
        for common in (Path("/usr/local/bin"), Path("/usr/bin"), Path.home() / ".local" / "bin"):
            if common.is_dir():
                dirs.append(common)
    return dirs


def _check_mpv() -> bool:
    """Check if python-mpv can load libmpv OR mpv.exe is available on PATH."""
    if shutil.which("mpv"):
        return True
    try:
        import mpv  # noqa: F401
        return True
    except Exception:
        return False


def _check_vlc() -> tuple[bool, Optional[str]]:
    """Check if libvlc / python-vlc is usable on Windows, macOS, or Linux."""
    candidate_dirs = [
        Path("C:/Program Files/VideoLAN/VLC"),
        Path("C:/Program Files (x86)/VideoLAN/VLC"),
        Path("/Applications/VLC.app/Contents/MacOS/lib"),
    ]
    vlc_dir: Optional[str] = None
    for d in candidate_dirs:
        if (d / "libvlc.dll").is_file() or (d / "libvlc.dylib").is_file():
            vlc_dir = str(d)
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(vlc_dir)
                except Exception:
                    pass
            os.environ["PATH"] = f"{vlc_dir}{os.pathsep}{os.environ.get('PATH', '')}"
            break
    try:
        import vlc  # noqa: F401
        inst = vlc.Instance("--no-video", "--quiet")
        if inst is not None:
            inst.release()
            return True, vlc_dir
    except Exception:
        pass
    return False, vlc_dir


def run_startup_checks() -> EnvStatus:
    """Initialize required folders and verify ffmpeg, ffprobe, and audio backends."""
    configure_windows_console()

    music_root = get_music_root()
    app_data_dir = get_app_data_dir()
    music_root.mkdir(parents=True, exist_ok=True)
    app_data_dir.mkdir(parents=True, exist_ok=True)
    (app_data_dir / "cache").mkdir(parents=True, exist_ok=True)

    extra_dirs = _discover_winget_ffmpeg_dirs()
    ffmpeg_path = _find_binary("ffmpeg", extra_dirs)
    ffprobe_path = _find_binary("ffprobe", extra_dirs)
    ffplay_path = _find_binary("ffplay", extra_dirs)

    mpv_ok = _check_mpv()
    vlc_ok, vlc_dir = _check_vlc()

    missing_critical: list[str] = []
    warnings: list[str] = []

    if not ffmpeg_path:
        missing_critical.append("ffmpeg")
    if not ffprobe_path:
        missing_critical.append("ffprobe")
    if not (mpv_ok or vlc_ok or ffplay_path):
        missing_critical.append("audio-player (mpv / vlc / ffplay)")
    elif not mpv_ok and vlc_ok:
        warnings.append("mpv not found; using VLC audio engine (full seek, pause, and volume supported).")
    elif not mpv_ok and not vlc_ok and ffplay_path:
        warnings.append("mpv and VLC not found; using ffplay fallback (limited seek).")

    return EnvStatus(
        music_root=music_root,
        app_data_dir=app_data_dir,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
        ffplay_path=ffplay_path,
        mpv_available=mpv_ok,
        vlc_available=vlc_ok,
        vlc_dir=vlc_dir,
        missing_critical=missing_critical,
        warnings=warnings,
    )
