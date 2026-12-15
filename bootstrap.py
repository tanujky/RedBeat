"""Plug-and-play cross-OS bootstrapper for RedBeat Elite (v2.0).

Uses only Python standard library so it can run on a fresh Python 3.10+ install,
detect the host OS (Windows, macOS, Linux), install missing Python dependencies,
and verify/attempt installation of ffmpeg, ffprobe, and an audio player (mpv/vlc).
"""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


MIN_PYTHON = (3, 10)

# (import_module_name, pip_requirement)
REQUIRED_PACKAGES: list[tuple[str, str]] = [
    ("textual", "textual>=8.0.0"),
    ("yt_dlp", "yt-dlp>=2026.1.1"),
    ("mutagen", "mutagen>=1.47.0"),
    ("ytmusicapi", "ytmusicapi>=1.10.0"),
    ("PIL", "pillow>=10.0.0"),
    ("requests", "requests>=2.31.0"),
    ("vlc", "python-vlc>=3.0.20123"),
    ("mpv", "python-mpv>=1.0.7"),
]


def _get_app_data_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("USERPROFILE") or Path.home())
    else:
        base = Path.home()
    return base / ".redbeat"


def _is_in_virtualenv() -> bool:
    return (
        hasattr(sys, "real_prefix")
        or (hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix)
    )


def _discover_extra_bin_dirs() -> list[Path]:
    dirs: list[Path] = []
    sys_name = platform.system()
    if sys_name == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if winget_root.is_dir():
                for pkg in winget_root.glob("*FFmpeg*"):
                    for bin_dir in pkg.rglob("bin"):
                        if (bin_dir / "ffmpeg.exe").is_file():
                            dirs.append(bin_dir)
                for pkg in winget_root.glob("*mpv*"):
                    for bin_dir in pkg.rglob("*"):
                        if bin_dir.is_dir() and (bin_dir / "mpv.exe").is_file():
                            dirs.append(bin_dir)
        for p in (
            Path("C:/ffmpeg/bin"),
            Path("C:/Program Files/ffmpeg/bin"),
            Path("C:/Program Files/VideoLAN/VLC"),
            Path("C:/Program Files (x86)/VideoLAN/VLC"),
            Path.home() / "scoop" / "shims",
            Path("C:/ProgramData/chocolatey/bin"),
        ):
            if p.is_dir():
                dirs.append(p)
    elif sys_name == "Darwin":
        for p in (Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
            if p.is_dir():
                dirs.append(p)
    else:
        for p in (Path("/usr/local/bin"), Path("/usr/bin"), Path.home() / ".local" / "bin"):
            if p.is_dir():
                dirs.append(p)
    return dirs


def _inject_extra_paths() -> None:
    extra = [str(d) for d in _discover_extra_bin_dirs() if str(d) not in os.environ.get("PATH", "")]
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra) + os.pathsep + os.environ.get("PATH", "")


def _install_pip_packages(missing_reqs: list[str]) -> bool:
    if not missing_reqs:
        return True
    print(f"[RedBeat Elite] Installing {len(missing_reqs)} missing Python package(s) for {platform.system()}...")
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", *missing_reqs]
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0 and not _is_in_virtualenv():
        # Retry with --break-system-packages for PEP 668 managed Linux/macOS Python
        res = subprocess.run([*cmd, "--break-system-packages"], check=False)
    return res.returncode == 0


def _try_install_system_tools(need_ffmpeg: bool, need_player: bool) -> None:
    """Attempt best-effort OS-native installation of ffmpeg and mpv/vlc if missing."""
    if not need_ffmpeg and not need_player:
        return

    sys_name = platform.system()
    print(f"[RedBeat Elite] Checking system media tools on {sys_name} ({platform.machine()})...")

    if sys_name == "Windows":
        if shutil.which("winget"):
            if need_ffmpeg:
                print("[RedBeat Elite] Installing FFmpeg via WinGet...")
                subprocess.run(
                    ["winget", "install", "--id", "Gyan.FFmpeg", "-e", "--accept-source-agreements", "--accept-package-agreements"],
                    check=False,
                )
            if need_player:
                print("[RedBeat Elite] Installing mpv media backend via WinGet...")
                subprocess.run(
                    ["winget", "install", "--id", "mpv.net", "-e", "--accept-source-agreements", "--accept-package-agreements"],
                    check=False,
                )
        elif shutil.which("scoop"):
            pkgs = ([] if not need_ffmpeg else ["ffmpeg"]) + ([] if not need_player else ["mpv"])
            if pkgs:
                print(f"[RedBeat Elite] Installing {', '.join(pkgs)} via Scoop...")
                subprocess.run(["scoop", "install", *pkgs], check=False)
        elif shutil.which("choco"):
            pkgs = ([] if not need_ffmpeg else ["ffmpeg"]) + ([] if not need_player else ["mpv"])
            if pkgs:
                subprocess.run(["choco", "install", "-y", *pkgs], check=False)
    elif sys_name == "Darwin":
        if shutil.which("brew"):
            pkgs = ([] if not need_ffmpeg else ["ffmpeg"]) + ([] if not need_player else ["mpv"])
            if pkgs:
                print(f"[RedBeat Elite] Installing {', '.join(pkgs)} via Homebrew...")
                subprocess.run(["brew", "install", *pkgs], check=False)
    elif sys_name == "Linux":
        pkgs = ([] if not need_ffmpeg else ["ffmpeg"]) + ([] if not need_player else ["mpv"])
        if pkgs:
            if shutil.which("apt-get"):
                print(f"[RedBeat Elite] Installing {', '.join(pkgs)} via apt-get...")
                subprocess.run(["sudo", "apt-get", "update"], check=False)
                subprocess.run(["sudo", "apt-get", "install", "-y", *pkgs], check=False)
            elif shutil.which("dnf"):
                subprocess.run(["sudo", "dnf", "install", "-y", *pkgs], check=False)
            elif shutil.which("pacman"):
                subprocess.run(["sudo", "pacman", "-S", "--noconfirm", *pkgs], check=False)

    _inject_extra_paths()


def _has_any_audio_player() -> bool:
    if shutil.which("mpv") or shutil.which("ffplay") or shutil.which("vlc"):
        return True
    if platform.system() == "Windows":
        if Path("C:/Program Files/VideoLAN/VLC/libvlc.dll").is_file() or Path("C:/Program Files (x86)/VideoLAN/VLC/libvlc.dll").is_file():
            return True
    elif platform.system() == "Darwin":
        if Path("/Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib").is_file():
            return True
    return False


def ensure_environment(auto_install_system: bool = True) -> dict:
    """Verify Python version, install missing pip modules, and auto-setup media tools."""
    if sys.version_info < MIN_PYTHON:
        raise RuntimeError(
            f"RedBeat Elite requires Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ "
            f"(detected {sys.version_info.major}.{sys.version_info.minor})."
        )

    _inject_extra_paths()

    missing_reqs: list[str] = []
    for mod_name, req in REQUIRED_PACKAGES:
        if importlib.util.find_spec(mod_name) is None:
            missing_reqs.append(req)

    installed_now = False
    if missing_reqs:
        ok = _install_pip_packages(missing_reqs)
        installed_now = True
        if not ok:
            print("[RedBeat Elite] Warning: Some Python packages could not be auto-installed. Continuing check...")

    need_ffmpeg = not (shutil.which("ffmpeg") and shutil.which("ffprobe"))
    need_player = not _has_any_audio_player()

    if auto_install_system and (need_ffmpeg or need_player):
        _try_install_system_tools(need_ffmpeg=need_ffmpeg, need_player=need_player)

    app_data = _get_app_data_dir()
    app_data.mkdir(parents=True, exist_ok=True)
    meta = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "auto_installed_python_pkgs": missing_reqs if installed_now else [],
        "ffmpeg_ready": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "audio_backend_ready": _has_any_audio_player(),
    }
    try:
        (app_data / "bootstrap.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception:
        pass
    return meta
