"""Async/threaded MP3 download queue, ffmpeg conversion, and mutagen ID3v2.4 cover art tagging."""

from __future__ import annotations

import io
import os
import queue
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import requests
import yt_dlp
from mutagen.id3 import APIC, COMM, ID3, TALB, TCON, TDRC, TIT2, TPE1, TRCK, TXXX, ID3NoHeaderError
from mutagen.mp3 import MP3
from PIL import Image, ImageOps

from core.dedup import compute_waveform_signature
from core.library import LocalLibrary
from core.models import DownloadProgress, Track, get_music_root, infer_genre_name, sanitize_filename
from core.youtube_client import YouTubeClient


ProgressCallback = Callable[[DownloadProgress], None]
CompleteCallback = Callable[[Track, DownloadProgress], None]


class Downloader:
    """Background worker queue for downloading YouTube tracks as tagged MP3s."""

    def __init__(
        self,
        yt_client: YouTubeClient,
        library: LocalLibrary,
        music_root: Optional[Path] = None,
        on_progress: Optional[ProgressCallback] = None,
        on_complete: Optional[CompleteCallback] = None,
    ) -> None:
        self.yt_client = yt_client
        self.library = library
        self.music_root = music_root or get_music_root()
        self.on_progress = on_progress
        self.on_complete = on_complete

        self._queue: queue.Queue[Track] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._active_lock = threading.Lock()
        self._queued_ids: set[str] = set()
        self._pending_count: int = 0

    def start(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._worker_loop, name="RedBeatDownloader", daemon=True)
        self._worker_thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    @property
    def pending_count(self) -> int:
        with self._active_lock:
            return self._pending_count

    def enqueue(self, track: Track) -> bool:
        """Add a track to the download queue. Returns False if already queued."""
        self.start()
        key = track.video_id or f"{track.artist}::{track.title}"
        with self._active_lock:
            if key in self._queued_ids:
                return False
            self._queued_ids.add(key)
            self._pending_count += 1

        self._emit(
            DownloadProgress(
                track_id=key,
                title=track.title,
                artist=track.artist,
                percent=0.0,
                stage="Queued...",
                genre=track.genre or "Uncategorized",
            )
        )
        self._queue.put(track)
        return True

    def enqueue_many(self, tracks: list[Track]) -> int:
        added = 0
        for t in tracks:
            if t.item_type == "track" and self.enqueue(t):
                added += 1
        return added

    def _emit(self, progress: DownloadProgress) -> None:
        if self.on_progress:
            try:
                self.on_progress(progress)
            except Exception:
                pass

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                track = self._queue.get(timeout=0.4)
            except queue.Empty:
                continue

            key = track.video_id or f"{track.artist}::{track.title}"
            try:
                result_track, progress = self._download_one(track, key)
                if self.on_complete and result_track is not None:
                    try:
                        self.on_complete(result_track, progress)
                    except Exception:
                        pass
            except Exception as exc:
                self._emit(
                    DownloadProgress(
                        track_id=key,
                        title=track.title,
                        artist=track.artist,
                        percent=0.0,
                        stage="Failed",
                        done=True,
                        error=str(exc),
                        genre=track.genre,
                    )
                )
            finally:
                with self._active_lock:
                    self._queued_ids.discard(key)
                    self._pending_count = max(0, self._pending_count - 1)
                self._queue.task_done()

    def _download_one(self, track: Track, key: str) -> tuple[Optional[Track], DownloadProgress]:
        url = track.webpage_url or (f"https://www.youtube.com/watch?v={track.video_id}" if track.video_id else "")
        if not url:
            err = "Track has no valid YouTube URL or video ID."
            prog = DownloadProgress(track_id=key, title=track.title, artist=track.artist, stage="Failed", done=True, error=err)
            self._emit(prog)
            return None, prog

        with tempfile.TemporaryDirectory(prefix="redbeat_dl_", ignore_cleanup_errors=True) as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            out_tmpl = str(tmp_dir / "%(id)s.%(ext)s")

            def progress_hook(d: dict[str, Any]) -> None:
                status = d.get("status")
                if status == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    downloaded = d.get("downloaded_bytes") or 0
                    pct = (downloaded / total * 100.0) if total > 0 else 0.0
                    speed = float(d.get("speed") or 0.0) / (1024 * 1024)
                    eta = d.get("eta")
                    self._emit(
                        DownloadProgress(
                            track_id=key,
                            title=track.title,
                            artist=track.artist,
                            percent=min(pct, 99.0),
                            speed_mb_s=speed,
                            eta_seconds=int(eta) if eta is not None else None,
                            stage="Downloading audio...",
                            genre=track.genre,
                        )
                    )
                elif status == "finished":
                    self._emit(
                        DownloadProgress(
                            track_id=key,
                            title=track.title,
                            artist=track.artist,
                            percent=99.0,
                            stage="Converting to 320kbps MP3...",
                            genre=track.genre,
                        )
                    )

            def postprocessor_hook(d: dict[str, Any]) -> None:
                if d.get("status") == "started":
                    self._emit(
                        DownloadProgress(
                            track_id=key,
                            title=track.title,
                            artist=track.artist,
                            percent=99.5,
                            stage="Converting to 320kbps MP3...",
                            genre=track.genre,
                        )
                    )

            ydl_opts: dict[str, Any] = {
                "format": "bestaudio/best",
                "outtmpl": out_tmpl,
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "progress_hooks": [progress_hook],
                "postprocessor_hooks": [postprocessor_hook],
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "0",
                    }
                ],
                **self.yt_client.ytdlp_auth_opts(),
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)

            # Locate converted MP3 inside tmp_dir
            mp3_candidates = list(tmp_dir.glob("*.mp3"))
            if not mp3_candidates:
                raise RuntimeError("FFmpeg did not produce an MP3 file.")
            temp_mp3 = mp3_candidates[0]

            # Resolve clean metadata
            title = track.title if track.title and track.title != "Unknown Title" else str(info.get("track") or info.get("title") or "Unknown Title")
            artist = track.artist if track.artist and track.artist != "Unknown Artist" else str(info.get("artist") or info.get("uploader") or info.get("channel") or "Unknown Artist")
            album = track.album or str(info.get("album") or "")
            genre = track.genre if (track.genre and track.genre != "Uncategorized") else infer_genre_name(
                info.get("genre"),
                tags=info.get("tags"),
                categories=info.get("categories"),
                title=title,
                artist=artist,
                album=album,
                playlist_tag=track.playlist_tag,
                description=str(info.get("description") or ""),
            )
            release_year = track.release_year or str(
                info.get("release_year") or (info.get("upload_date", "")[:4] if info.get("upload_date") else "")
            )
            thumb_url = track.thumbnail_url or str(info.get("thumbnail") or "")
            video_id = track.video_id or str(info.get("id") or "")
            webpage_url = str(info.get("webpage_url") or url)

            self._emit(
                DownloadProgress(
                    track_id=key,
                    title=title,
                    artist=artist,
                    percent=99.8,
                    stage="Embedding Metadata...",
                    genre=genre,
                )
            )

            downloaded_at = datetime.now().strftime("%Y-%m-%d %H:%M")
            cover_bytes = self._fetch_square_cover_jpeg(thumb_url)
            self._embed_id3_tags(
                mp3_path=temp_mp3,
                title=title,
                artist=artist,
                album=album,
                genre=genre,
                release_year=release_year,
                track_number=track.track_number,
                webpage_url=webpage_url,
                video_id=video_id,
                playlist_tag=track.playlist_tag,
                downloaded_at=downloaded_at,
                cover_jpeg=cover_bytes,
            )

            # Determine final destination: %USERPROFILE%\Desktop\RedBeat_Music\<Genre>\<Artist> - <Title>.mp3
            genre_folder = sanitize_filename(genre, "Uncategorized")
            dest_dir = self.music_root / genre_folder
            dest_dir.mkdir(parents=True, exist_ok=True)

            safe_artist = sanitize_filename(artist, "Unknown Artist")
            safe_title = sanitize_filename(title, "Unknown Title")
            base_name = f"{safe_artist} - {safe_title}"
            dest_path = dest_dir / f"{base_name}.mp3"

            # Avoid overwriting different tracks on collision; overwrite if same video_id
            reused_index = 0
            if dest_path.exists():
                existing = self.library.find_local_match(video_id=video_id)
                if existing and Path(existing.local_path or "") == dest_path:
                    reused_index = existing.track_index
                else:
                    counter = 2
                    while dest_path.exists():
                        dest_path = dest_dir / f"{base_name} ({counter}).mp3"
                        counter += 1

            shutil.move(str(temp_mp3), str(dest_path))

            audio_info = MP3(dest_path).info
            duration = float(getattr(audio_info, "length", 0.0) or track.duration or 0.0)
            bitrate = int(getattr(audio_info, "bitrate", 0) or 0) // 1000
            size_bytes = dest_path.stat().st_size

            assigned_index = reused_index if reused_index > 0 else self.library.allocate_next_number()
            wave_sig = compute_waveform_signature(dest_path)

            final_track = Track(
                video_id=video_id,
                title=title,
                artist=artist,
                album=album,
                genre=genre,
                duration=duration,
                release_year=release_year,
                track_number=track.track_number,
                thumbnail_url=thumb_url,
                webpage_url=webpage_url,
                local_path=str(dest_path),
                playlist_tag=track.playlist_tag,
                bitrate_kbps=bitrate,
                file_size_bytes=size_bytes,
                source_kind="local",
                item_type="track",
                track_index=assigned_index,
                downloaded_at=downloaded_at,
                waveform_sig=wave_sig,
            )
            self.library.upsert_track(final_track)

            done_prog = DownloadProgress(
                track_id=key,
                title=title,
                artist=artist,
                percent=100.0,
                stage=f"Saved as #{assigned_index}",
                done=True,
                output_path=str(dest_path),
                genre=genre,
            )
            self._emit(done_prog)
            return final_track, done_prog

    @staticmethod
    def _fetch_square_cover_jpeg(thumbnail_url: str, size: int = 600) -> Optional[bytes]:
        if not thumbnail_url:
            return None
        try:
            resp = requests.get(thumbnail_url, timeout=12)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            square = ImageOps.fit(img, (size, size), method=Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            square.save(buf, format="JPEG", quality=92)
            return buf.getvalue()
        except Exception:
            return None

    @staticmethod
    def _embed_id3_tags(
        mp3_path: Path,
        title: str,
        artist: str,
        album: str,
        genre: str,
        release_year: str,
        track_number: str,
        webpage_url: str,
        video_id: str,
        playlist_tag: str,
        downloaded_at: str,
        cover_jpeg: Optional[bytes],
    ) -> None:
        """Write ID3v2.4 metadata and cover art (APIC) compatible with Windows File Explorer."""
        try:
            tags = ID3(mp3_path)
        except ID3NoHeaderError:
            tags = ID3()

        tags.delall("TIT2")
        tags.delall("TPE1")
        tags.delall("TALB")
        tags.delall("TCON")
        tags.delall("TDRC")
        tags.delall("TRCK")
        tags.delall("COMM")
        tags.delall("APIC")

        tags.add(TIT2(encoding=3, text=title))
        tags.add(TPE1(encoding=3, text=artist))
        if album:
            tags.add(TALB(encoding=3, text=album))
        tags.add(TCON(encoding=3, text=genre or "Uncategorized"))
        if release_year:
            tags.add(TDRC(encoding=3, text=release_year))
        if track_number:
            tags.add(TRCK(encoding=3, text=track_number))
        if webpage_url:
            tags.add(COMM(encoding=3, lang="eng", desc="YouTube", text=webpage_url))
        if video_id:
            tags.add(TXXX(encoding=3, desc="REDBEAT_VIDEO_ID", text=video_id))
        if playlist_tag:
            tags.add(TXXX(encoding=3, desc="REDBEAT_PLAYLIST", text=playlist_tag))
        if downloaded_at:
            tags.add(TXXX(encoding=3, desc="REDBEAT_DATE", text=downloaded_at))
        if cover_jpeg:
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/jpeg",
                    type=3,  # Front cover
                    desc="Cover",
                    data=cover_jpeg,
                )
            )

        # v2_version=3 or 4: ID3v2.4 is requested in prompt; mutagen supports v2_version=4 natively.
        # Note: Windows 11 File Explorer reads ID3v2.3 & ID3v2.4 APIC/TIT2/TPE1/TALB/TCON.
        tags.save(mp3_path, v2_version=4)
