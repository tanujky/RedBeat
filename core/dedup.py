"""Duplicate detection engine: Exact Name + Playback Time & Sound Wave Fingerprint matching."""

from __future__ import annotations

import array
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from core.models import Track


_NOISE_PATTERNS = re.compile(
    r"\((official\s*(music\s*)?(video|audio|lyric\s*video|visualizer))|"
    r"\[(official\s*(music\s*)?(video|audio|lyric\s*video|visualizer))|"
    r"\(lyrics?\)|\[lyrics?\]|\(hd\)|\[hd\]|\(4k\)|\[4k\]|"
    r"\(audio\)|\[audio\]|\(explicit\)|\[explicit\]",
    re.IGNORECASE,
)


def normalize_song_text(text: str) -> str:
    """Normalize track title or artist for exact-name duplicate comparison."""
    cleaned = _NOISE_PATTERNS.sub("", text or "")
    cleaned = re.sub(r"[^\w\s]", " ", cleaned.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_exact_name_and_time_match(a: Track, b: Track, time_tolerance_sec: float = 3.0) -> bool:
    """Return True if two tracks share exact normalized title (and artist if present) and playback duration."""
    ta = normalize_song_text(a.title)
    tb = normalize_song_text(b.title)
    if not ta or not tb or ta != tb:
        return False

    aa = normalize_song_text(a.artist)
    ab = normalize_song_text(b.artist)
    if aa and ab and aa != "unknown artist" and ab != "unknown artist":
        # Allow match if either exact artist matches or one contains the other (e.g. feat. artists)
        if aa != ab and aa not in ab and ab not in aa:
            return False

    if a.duration > 0 and b.duration > 0:
        return abs(a.duration - b.duration) <= time_tolerance_sec
    return True


def find_existing_download(candidate: Track, local_tracks: list[Track]) -> Optional[Track]:
    """Check if a streaming track is already downloaded locally (by video_id or exact name + time)."""
    if candidate.video_id:
        for lt in local_tracks:
            if lt.video_id and lt.video_id == candidate.video_id and lt.is_local:
                return lt
    for lt in local_tracks:
        if lt.is_local and is_exact_name_and_time_match(candidate, lt):
            return lt
    return None


def compute_waveform_signature(mp3_path: str | Path, num_windows: int = 48) -> str:
    """Compute a compact sound wave signature (RMS envelope, ZCR pitch profile, crest factor) using ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    path = Path(mp3_path)
    if not ffmpeg_bin or not path.is_file():
        return ""

    cmd = [
        ffmpeg_bin,
        "-i", str(path),
        "-vn",
        "-ac", "1",
        "-ar", "4000",
        "-t", "45",
        "-f", "s16le",
        "-loglevel", "error",
        "pipe:1",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20, creationflags=creationflags)
        if proc.returncode != 0 or len(proc.stdout) < num_windows * 4:
            return ""
        raw_bytes = proc.stdout
        even_len = len(raw_bytes) - (len(raw_bytes) % 2)
        samples = array.array("h")
        samples.frombytes(raw_bytes[:even_len])
        total = len(samples)
        if total < num_windows * 2:
            return ""

        win_size = total // num_windows
        rms_vals: list[float] = []
        zcr_vals: list[float] = []
        crest_vals: list[float] = []

        for w in range(num_windows):
            start = w * win_size
            end = start + win_size
            seg = samples[start:end]
            sq_sum = 0.0
            peak = 1.0
            crossings = 0
            prev = seg[0]
            for s in seg:
                fs = float(s)
                sq_sum += fs * fs
                afs = abs(fs)
                if afs > peak:
                    peak = afs
                if (s >= 0 > prev) or (s < 0 <= prev):
                    crossings += 1
                prev = s
            rms = math.sqrt(sq_sum / len(seg))
            rms_vals.append(rms)
            zcr_vals.append(crossings / max(1, len(seg) - 1))
            crest_vals.append(min(10.0, peak / max(1.0, rms)))

        mean_rms = sum(rms_vals) / len(rms_vals) or 1.0
        rel_rms = [round(v / mean_rms, 4) for v in rms_vals]
        zcr_rounded = [round(v, 4) for v in zcr_vals]
        crest_rounded = [round(v / 10.0, 4) for v in crest_vals]
        return json.dumps({"r": rel_rms, "z": zcr_rounded, "c": crest_rounded})
    except Exception:
        return ""


def _pearson_or_l1_similarity(a: list[float], b: list[float]) -> float:
    n = len(a)
    if n == 0 or n != len(b):
        return 0.0
    ma = sum(a) / n
    mb = sum(b) / n
    da = [x - ma for x in a]
    db = [y - mb for y in b]
    na = math.sqrt(sum(x * x for x in da))
    nb = math.sqrt(sum(y * y for y in db))
    l1_sim = max(0.0, 1.0 - (sum(abs(x - y) for x, y in zip(a, b)) / max(1e-6, sum(abs(x) + abs(y) for x, y in zip(a, b)))))
    if na > 1e-3 and nb > 1e-3:
        corr = sum(x * y for x, y in zip(da, db)) / (na * nb)
        corr_01 = max(0.0, min(1.0, (corr + 1.0) / 2.0))
        return 0.65 * corr_01 + 0.35 * l1_sim
    return l1_sim


def _l1_similarity(a: list[float], b: list[float], scale: float = 1.0) -> float:
    if not a or len(a) != len(b):
        return 0.0
    diff = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
    return max(0.0, 1.0 - diff * scale)


def waveform_similarity(sig_a: str, sig_b: str) -> float:
    """Return similarity [0.0..1.0] between two cached sound wave signatures."""
    if not sig_a or not sig_b:
        return 0.0
    try:
        da = json.loads(sig_a)
        db = json.loads(sig_b)
        if not isinstance(da, dict) or not isinstance(db, dict):
            return 0.0
        ra, rb = da.get("r", []), db.get("r", [])
        za, zb = da.get("z", []), db.get("z", [])
        ca, cb = da.get("c", []), db.get("c", [])
        if not ra or len(ra) != len(rb):
            return 0.0
        rms_sim = _pearson_or_l1_similarity(ra, rb)
        zcr_sim = _l1_similarity(za, zb, scale=4.0)
        crest_sim = _l1_similarity(ca, cb, scale=2.5)
        return max(0.0, min(1.0, 0.45 * rms_sim + 0.40 * zcr_sim + 0.15 * crest_sim))
    except Exception:
        return 0.0


@dataclass
class DuplicateCandidate:
    """A duplicate track matched against a primary kept track."""

    track: Track
    keep_track: Track
    reason: str
    similarity_pct: float = 100.0


@dataclass
class DuplicateScanResult:
    """Summary of a duplicate scan across local tracks."""

    candidates: list[DuplicateCandidate] = field(default_factory=list)
    scanned_count: int = 0
    mode: str = "both"


def scan_duplicates(
    tracks: list[Track],
    mode: str = "both",  # "name_time" | "waveform" | "both"
    wave_threshold: float = 0.93,
    library_updater=None,
) -> DuplicateScanResult:
    """Detect duplicate songs by exact name + playback time and/or sound wave fingerprint."""
    local_only = [t for t in tracks if t.is_local and t.local_path]
    # Sort so lowest track_index (or oldest downloaded) is preserved as the canonical copy
    ordered = sorted(
        local_only,
        key=lambda t: (t.track_index if t.track_index > 0 else 999999, t.downloaded_at or "9999", t.local_path or ""),
    )

    if mode in ("waveform", "both"):
        for t in ordered:
            if not t.waveform_sig and t.local_path:
                sig = compute_waveform_signature(t.local_path)
                if sig:
                    t.waveform_sig = sig
                    if library_updater is not None:
                        try:
                            library_updater(t)
                        except Exception:
                            pass

    candidates: list[DuplicateCandidate] = []
    marked_paths: set[str] = set()

    for i, base in enumerate(ordered):
        if base.local_path in marked_paths:
            continue
        for other in ordered[i + 1 :]:
            if not other.local_path or other.local_path in marked_paths:
                continue

            matched = False
            reason = ""
            sim_pct = 0.0

            if mode in ("name_time", "both") and is_exact_name_and_time_match(base, other):
                matched = True
                reason = "Exact Name + Duration"
                sim_pct = 100.0

            if mode in ("waveform", "both") and base.waveform_sig and other.waveform_sig:
                dur_ok = True
                if base.duration > 0 and other.duration > 0:
                    dur_ok = abs(base.duration - other.duration) <= 4.0
                if dur_ok:
                    sim = waveform_similarity(base.waveform_sig, other.waveform_sig)
                    if sim >= wave_threshold:
                        sim_pct = round(sim * 100.0, 1)
                        reason = f"Name + Time & Wave ({sim_pct}%)" if matched else f"Sound Wave ({sim_pct}%)"
                        matched = True

            if matched:
                marked_paths.add(other.local_path)
                candidates.append(
                    DuplicateCandidate(
                        track=other,
                        keep_track=base,
                        reason=reason,
                        similarity_pct=sim_pct,
                    )
                )

    return DuplicateScanResult(candidates=candidates, scanned_count=len(ordered), mode=mode)
