"""Audio playback engine supporting mpv (python-mpv / IPC), VLC (python-vlc), and ffplay."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core.models import Track


@dataclass
class PlaybackState:
    """Snapshot of current player state for UI rendering."""

    track: Optional[Track] = None
    is_playing: bool = False
    is_paused: bool = False
    is_loading: bool = False
    position: float = 0.0
    duration: float = 0.0
    volume: int = 85
    loop_mode: str = "off"  # "off" | "one" | "all"
    backend: str = "none"
    queue_index: int = -1
    queue_length: int = 0
    error: str = ""


class _MpvBackend:
    """mpv backend using python-mpv."""

    name = "mpv"

    def __init__(self) -> None:
        import mpv

        self._mpv = mpv.MPV(video=False, ytdl=False, input_default_bindings=False, input_vo_keyboard=False)
        self._ended = False

        @self._mpv.event_callback("end-file")
        def _on_end(event):
            reason = getattr(event, "reason", None)
            if str(reason).lower().endswith("eof") or reason == 0:
                self._ended = True

    def play(self, source: str, is_local: bool) -> None:
        self._ended = False
        self._mpv.pause = False
        self._mpv.play(source)

    def pause(self, paused: bool) -> None:
        self._mpv.pause = paused

    def stop(self) -> None:
        self._ended = False
        try:
            self._mpv.command("stop")
        except Exception:
            pass

    def seek(self, seconds: float) -> None:
        try:
            self._mpv.seek(max(0.0, seconds), reference="absolute")
        except Exception:
            pass

    def set_volume(self, volume: int) -> None:
        self._mpv.volume = max(0, min(100, volume))

    def get_position(self) -> float:
        try:
            val = self._mpv.time_pos
            return float(val) if val is not None else 0.0
        except Exception:
            return 0.0

    def get_duration(self) -> float:
        try:
            val = self._mpv.duration
            return float(val) if val is not None else 0.0
        except Exception:
            return 0.0

    def is_ended(self) -> bool:
        return self._ended

    def is_playing(self) -> bool:
        try:
            return not bool(self._mpv.idle_active)
        except Exception:
            return False

    def shutdown(self) -> None:
        try:
            self._mpv.terminate()
        except Exception:
            pass


class _VlcBackend:
    """VLC backend using python-vlc with clean Windows media handle release."""

    name = "vlc"

    def __init__(self) -> None:
        for d in (Path("C:/Program Files/VideoLAN/VLC"), Path("C:/Program Files (x86)/VideoLAN/VLC")):
            if (d / "libvlc.dll").is_file():
                if hasattr(os, "add_dll_directory"):
                    try:
                        os.add_dll_directory(str(d))
                    except Exception:
                        pass
                os.environ["PATH"] = f"{d}{os.pathsep}{os.environ.get('PATH', '')}"
                break

        import vlc

        self._vlc = vlc
        self._instance = vlc.Instance("--no-video", "--quiet")
        self._player = self._instance.media_player_new()
        self._current_media = None
        self._started_at = 0.0

    def play(self, source: str, is_local: bool) -> None:
        self.stop()
        if is_local:
            media = self._instance.media_new_path(str(Path(source).resolve()))
        else:
            media = self._instance.media_new_location(source)
            media.add_option(":network-caching=1200")
            media.add_option(":http-reconnect")
        self._current_media = media
        self._player.set_media(media)
        self._player.play()
        self._started_at = time.monotonic()

    def pause(self, paused: bool) -> None:
        state = self._player.get_state()
        if paused and state == self._vlc.State.Playing:
            self._player.set_pause(1)
        elif not paused and state == self._vlc.State.Paused:
            self._player.set_pause(0)

    def stop(self) -> None:
        try:
            self._player.stop()
        except Exception:
            pass
        try:
            self._player.set_media(None)
        except Exception:
            pass
        if self._current_media is not None:
            try:
                self._current_media.release()
            except Exception:
                pass
            self._current_media = None
        # Give Windows a moment to release file handles cleanly
        time.sleep(0.08)

    def seek(self, seconds: float) -> None:
        try:
            ms = max(0, int(seconds * 1000))
            self._player.set_time(ms)
        except Exception:
            pass

    def set_volume(self, volume: int) -> None:
        try:
            self._player.audio_set_volume(max(0, min(100, int(volume))))
        except Exception:
            pass

    def get_position(self) -> float:
        try:
            ms = self._player.get_time()
            return max(0.0, ms / 1000.0) if ms and ms > 0 else 0.0
        except Exception:
            return 0.0

    def get_duration(self) -> float:
        try:
            ms = self._player.get_length()
            return max(0.0, ms / 1000.0) if ms and ms > 0 else 0.0
        except Exception:
            return 0.0

    def is_ended(self) -> bool:
        try:
            state = self._player.get_state()
            # Ignore Ended in the first 0.5s while buffering
            if state == self._vlc.State.Ended and (time.monotonic() - self._started_at) > 0.5:
                return True
        except Exception:
            pass
        return False

    def is_playing(self) -> bool:
        try:
            state = self._player.get_state()
            return state in (
                self._vlc.State.Playing,
                self._vlc.State.Paused,
                self._vlc.State.Buffering,
                self._vlc.State.Opening,
            )
        except Exception:
            return False

    def shutdown(self) -> None:
        self.stop()
        try:
            self._player.release()
            self._instance.release()
        except Exception:
            pass


class _FfplayBackend:
    """Fallback audio backend using ffplay subprocess."""

    name = "ffplay"

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._volume = 85
        self._start_time = 0.0
        self._offset = 0.0
        self._paused = False
        self._pause_started = 0.0
        self._last_source = ""
        self._ended = False

    def play(self, source: str, is_local: bool, start_sec: float = 0.0) -> None:
        self.stop()
        self._last_source = source
        self._offset = start_sec
        self._start_time = time.monotonic()
        self._paused = False
        self._ended = False
        cmd = [
            "ffplay",
            "-nodisp",
            "-autoexit",
            "-loglevel",
            "quiet",
            "-volume",
            str(self._volume),
        ]
        if start_sec > 0:
            cmd.extend(["-ss", f"{start_sec:.2f}"])
        cmd.append(source)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags)

    def pause(self, paused: bool) -> None:
        # ffplay doesn't support interactive pause without IPC; emulate by stopping at pos and resuming on unpause
        if paused and not self._paused:
            self._offset = self.get_position()
            self._paused = True
            self._terminate_proc()
        elif not paused and self._paused:
            self._paused = False
            if self._last_source:
                self.play(self._last_source, is_local=Path(self._last_source).is_file(), start_sec=self._offset)

    def _terminate_proc(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def stop(self) -> None:
        self._terminate_proc()
        self._paused = False
        self._ended = False
        self._offset = 0.0

    def seek(self, seconds: float) -> None:
        if self._last_source:
            self.play(self._last_source, is_local=Path(self._last_source).is_file(), start_sec=max(0.0, seconds))

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, volume))

    def get_position(self) -> float:
        if self._paused:
            return self._offset
        if self._proc is None:
            return 0.0
        return self._offset + max(0.0, time.monotonic() - self._start_time)

    def get_duration(self) -> float:
        return 0.0

    def is_ended(self) -> bool:
        if self._proc is not None and not self._paused and self._proc.poll() is not None:
            return True
        return False

    def is_playing(self) -> bool:
        if self._paused:
            return True
        return self._proc is not None and self._proc.poll() is None

    def shutdown(self) -> None:
        self.stop()


class AudioPlayer:
    """Thread-safe audio engine managing playback, seek, queue, loop, and Windows lock release."""

    def __init__(self, initial_volume: int = 85, loop_mode: str = "off") -> None:
        self._lock = threading.RLock()
        self._backend = self._create_backend()
        self._volume = max(0, min(100, initial_volume))
        self._loop_mode = loop_mode if loop_mode in ("off", "one", "all") else "off"
        if self._backend:
            self._backend.set_volume(self._volume)

        self._current_track: Optional[Track] = None
        self._is_paused: bool = False
        self._is_loading: bool = False
        self._queue: list[Track] = []
        self._queue_index: int = -1
        self._last_error: str = ""

    @staticmethod
    def _create_backend():
        try:
            return _MpvBackend()
        except Exception:
            pass
        try:
            return _VlcBackend()
        except Exception:
            pass
        if shutil.which("ffplay"):
            return _FfplayBackend()
        return None

    @property
    def backend_name(self) -> str:
        return self._backend.name if self._backend else "none"

    def set_queue(self, tracks: list[Track], current_index: int = 0) -> None:
        with self._lock:
            self._queue = [t for t in tracks if t.item_type == "track"]
            if self._queue and 0 <= current_index < len(self._queue):
                self._queue_index = current_index
            elif self._queue:
                self._queue_index = 0
            else:
                self._queue_index = -1

    def set_loading(self, track: Track) -> None:
        with self._lock:
            self._current_track = track
            self._is_loading = True
            self._is_paused = False
            self._last_error = ""

    def play_source(self, track: Track, source: str, is_local: bool) -> None:
        with self._lock:
            self._last_error = ""
            self._current_track = track
            self._is_loading = False
            self._is_paused = False
            if not self._backend:
                self._last_error = "No audio backend available (install mpv, VLC, or ffmpeg)."
                return
            self._backend.set_volume(self._volume)
            self._backend.play(source, is_local=is_local)

    def set_error(self, message: str) -> None:
        with self._lock:
            self._is_loading = False
            self._last_error = message

    def toggle_pause(self) -> bool:
        with self._lock:
            if not self._backend or not self._current_track:
                return False
            self._is_paused = not self._is_paused
            self._backend.pause(self._is_paused)
            return self._is_paused

    def stop(self) -> None:
        with self._lock:
            if self._backend:
                self._backend.stop()
            self._is_paused = False
            self._is_loading = False
            self._current_track = None

    def release_if_playing_path(self, path: str) -> bool:
        """If the given local file path is currently loaded/playing, stop and release handle immediately."""
        target = str(Path(path).resolve())
        with self._lock:
            if self._current_track and self._current_track.local_path:
                cur = str(Path(self._current_track.local_path).resolve())
                if cur.lower() == target.lower():
                    self.stop()
                    time.sleep(0.15)
                    return True
        return False

    def seek(self, seconds: float) -> None:
        with self._lock:
            if not self._backend or not self._current_track:
                return
            dur = self.get_duration()
            clamped = max(0.0, min(seconds, dur)) if dur > 0 else max(0.0, seconds)
            self._backend.seek(clamped)

    def seek_relative(self, delta_seconds: float) -> None:
        with self._lock:
            pos = self.get_position()
            self.seek(pos + delta_seconds)

    def seek_percent(self, percent: float) -> None:
        with self._lock:
            dur = self.get_duration()
            if dur > 0:
                self.seek(dur * max(0.0, min(1.0, percent)))

    def adjust_volume(self, delta: int) -> int:
        with self._lock:
            self._volume = max(0, min(100, self._volume + delta))
            if self._backend:
                self._backend.set_volume(self._volume)
            return self._volume

    def cycle_loop_mode(self) -> str:
        with self._lock:
            order = ["off", "all", "one"]
            idx = order.index(self._loop_mode) if self._loop_mode in order else 0
            self._loop_mode = order[(idx + 1) % len(order)]
            return self._loop_mode

    def get_position(self) -> float:
        if not self._backend:
            return 0.0
        return self._backend.get_position()

    def get_duration(self) -> float:
        backend_dur = self._backend.get_duration() if self._backend else 0.0
        if backend_dur > 0:
            return backend_dur
        if self._current_track and self._current_track.duration > 0:
            return self._current_track.duration
        return 0.0

    def next_queue_track(self, wrap: bool = True) -> Optional[Track]:
        with self._lock:
            if not self._queue:
                return None
            if self._queue_index + 1 < len(self._queue):
                self._queue_index += 1
                return self._queue[self._queue_index]
            if wrap and self._queue:
                self._queue_index = 0
                return self._queue[0]
            return None

    def prev_queue_track(self) -> Optional[Track]:
        with self._lock:
            if not self._queue:
                return None
            if self._queue_index - 1 >= 0:
                self._queue_index -= 1
                return self._queue[self._queue_index]
            self._queue_index = len(self._queue) - 1
            return self._queue[self._queue_index]

    def check_track_ended(self) -> Optional[Track]:
        """If playback ended naturally, return the next Track to play (respecting loop_mode) or None."""
        with self._lock:
            if not self._backend or not self._current_track or self._is_loading or self._is_paused:
                return None
            if not self._backend.is_ended():
                return None
            if self._loop_mode == "one":
                return self._current_track
            if self._loop_mode == "all":
                return self.next_queue_track(wrap=True)
            # loop_mode == "off": advance if another track remains in queue
            if self._queue and self._queue_index + 1 < len(self._queue):
                self._queue_index += 1
                return self._queue[self._queue_index]
            self.stop()
            return None

    def get_state(self) -> PlaybackState:
        with self._lock:
            playing = bool(self._backend and self._backend.is_playing())
            return PlaybackState(
                track=self._current_track,
                is_playing=playing and not self._is_paused,
                is_paused=self._is_paused,
                is_loading=self._is_loading,
                position=self.get_position() if (playing or self._is_paused) else 0.0,
                duration=self.get_duration(),
                volume=self._volume,
                loop_mode=self._loop_mode,
                backend=self.backend_name,
                queue_index=self._queue_index,
                queue_length=len(self._queue),
                error=self._last_error,
            )

    def shutdown(self) -> None:
        with self._lock:
            if self._backend:
                self._backend.shutdown()
