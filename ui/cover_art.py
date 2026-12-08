"""Thumbnail fetcher and 24-bit RGB Unicode half-block album art renderer."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Optional

import requests
from mutagen.id3 import ID3
from PIL import Image, ImageOps
from rich.style import Style
from rich.text import Text

from core.models import Track, get_app_data_dir


_MEM_CACHE: dict[str, Text] = {}


def render_placeholder_art(width: int = 24, height_chars: int = 10) -> Text:
    """Render a sleek Red & Obsidian placeholder album art block."""
    text = Text()
    mid_y = height_chars // 2
    for row in range(height_chars):
        if row == 0 or row == height_chars - 1:
            text.append("█" * width, style=Style(color="#E50914", bgcolor="#0D0D0D"))
        elif row == mid_y - 1:
            label = " ♪  REDBEAT  ♪ ".center(width)
            text.append(label, style=Style(color="#FF1E27", bgcolor="#141414", bold=True))
        elif row == mid_y:
            sub = " CRIMSON AUDIO ".center(width)
            text.append(sub, style=Style(color="#A0A0A0", bgcolor="#141414"))
        else:
            line = "█" + (" " * (width - 2)) + "█"
            text.append(line, style=Style(color="#4A0A0E", bgcolor="#141414"))
        if row < height_chars - 1:
            text.append("\n")
    return text


def image_bytes_to_halfblock(raw_bytes: bytes, width: int = 28, height_chars: int = 13) -> Text:
    """Convert image bytes into crisp 24-bit RGB Unicode half-block ('▀') Rich Text."""
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    target_px_h = height_chars * 2
    squared = ImageOps.fit(img, (width, target_px_h), method=Image.Resampling.LANCZOS)
    pixels = squared.load()

    text = Text()
    for y in range(0, target_px_h, 2):
        for x in range(width):
            r1, g1, b1 = pixels[x, y]
            r2, g2, b2 = pixels[x, min(y + 1, target_px_h - 1)]
            fg = f"#{r1:02x}{g1:02x}{b1:02x}"
            bg = f"#{r2:02x}{g2:02x}{b2:02x}"
            text.append("▀", style=Style(color=fg, bgcolor=bg))
        if y + 2 < target_px_h:
            text.append("\n")
    return text


def _extract_local_apic(mp3_path: str) -> Optional[bytes]:
    try:
        tags = ID3(mp3_path)
        for key in tags.keys():
            if key.startswith("APIC"):
                return bytes(tags[key].data)
    except Exception:
        pass
    return None


def get_track_cover_art(track: Optional[Track], width: int = 24, height_chars: int = 10) -> Text:
    """Load cover art from local MP3 APIC tag or remote thumbnail URL with disk/RAM cache."""
    if track is None:
        return render_placeholder_art(width=width, height_chars=height_chars)

    cache_key = f"{track.local_path or ''}|{track.thumbnail_url or ''}|{width}x{height_chars}"
    if cache_key in _MEM_CACHE:
        return _MEM_CACHE[cache_key]

    raw_bytes: Optional[bytes] = None
    if track.local_path and Path(track.local_path).is_file():
        raw_bytes = _extract_local_apic(track.local_path)

    if raw_bytes is None and track.thumbnail_url:
        cache_dir = get_app_data_dir() / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        url_hash = hashlib.sha256(track.thumbnail_url.encode("utf-8")).hexdigest()[:24]
        disk_file = cache_dir / f"{url_hash}.jpg"
        if disk_file.is_file():
            try:
                raw_bytes = disk_file.read_bytes()
            except Exception:
                raw_bytes = None
        if raw_bytes is None:
            try:
                resp = requests.get(track.thumbnail_url, timeout=8)
                resp.raise_for_status()
                raw_bytes = resp.content
                try:
                    disk_file.write_bytes(raw_bytes)
                except Exception:
                    pass
            except Exception:
                raw_bytes = None

    if raw_bytes:
        try:
            art = image_bytes_to_halfblock(raw_bytes, width=width, height_chars=height_chars)
            _MEM_CACHE[cache_key] = art
            return art
        except Exception:
            pass

    return render_placeholder_art(width=width, height_chars=height_chars)
