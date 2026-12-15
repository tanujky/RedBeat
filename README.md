# ▶ RedBeat Elite (`v2.0.0`)

**Plug-and-Play Crimson & Obsidian Terminal Music Suite (`ytm-red-tui` v2)** — search, stream, download, auto-categorize, number, date-track, waveform-deduplicate, and play YouTube & YouTube Music tracks as high-quality ID3v2.4 MP3s directly from your terminal.

> **Created by Dr. Tanuj Kumar Yadav** — [TKYLabs.in](https://TKYLabs.in)  
> For public insights, collaboration, research inquiries, or feedback, contact: **tkylabs.in@gmail.com**

---

## 🎯 What You Can Achieve with RedBeat Elite

- **Zero-Config Plug-and-Play Setup:** Simply clone or download the repository and run `python main.py` (or double-click `run_redbeat.bat` / run `./run_redbeat.sh`). On first launch, `bootstrap.py` automatically detects your OS (**Windows, macOS, or Linux**), checks Python compatibility, installs missing Python dependencies via `pip`, and installs/locates `ffmpeg`, `ffprobe`, and an audio backend (`mpv` / `VLC` / `ffplay`).
- **Stream & Download Without Mandatory Login:** Search songs, albums, playlists, charts, and YouTube Music Moods & Genres out-of-the-box in **Guest Mode**, or optionally sign in (`Ctrl+L`) via browser cookies (`Chrome`, `Brave`, `Edge`, `Firefox`) or `ytmusicapi` `headers_auth.json` / `oauth.json` to access **Liked Songs**, **Saved Playlists**, and **Listen History**.
- **Smart Auto-Categorization & Full ID3v2.4 Tagging:** Automatically sorts downloaded MP3s into genre folders (`Lo-Fi`, `Electronic`, `Hip-Hop`, `Bollywood & Desi`, `Pop`, `Rock`, `Classical`, `Jazz`, `R&B`, `Phonk`, `Synthwave`, `Workout`, `Ambient`, or `Uncategorized`) under `~/Desktop/RedBeat_Music/<Genre>/<Artist> - <Title>.mp3` with embedded ID3v2.4 tags (`TIT2`, `TPE1`, `TALB`, `TCON`, `TDRC`, `TRCK`, `COMM`) and `600x600` square JPEG cover art (`APIC`).
- **Sequential Numbering System (`#1, #2, #3...`) + Download Dates + Number Reuse:**
  - Every downloaded (or refreshed) local MP3 gets a persistent sequential `#Number` and `YYYY-MM-DD HH:MM` download timestamp.
  - Filter your local library instantly by **`#number`** (e.g., `#4`), **date** (`2026-12-15`), **title**, **artist**, or **genre**.
  - When you delete song `#2`, **`#2` is returned to the reusable pool** and automatically assigned to the next song you download or refresh.
- **In-Built "Already Downloaded" & Sound-Wave Duplicate Filter:**
  - **Pre-Download Protection:** Search results flag existing songs (`[✓ MP3 #N]`). Pressing `D` on a song already in your library (matched by `video_id` or **Exact Normalized Name + Playback Duration**) alerts you and offers to play the existing copy or download again.
  - **Duplicate & Sound Wave Manager (`F` or `〰 Dup/Wave Filter`):** Scan your entire library by:
    1. **Exact Name + Playback Time** (`±3s`)
    2. **Audio Sound Wave Fingerprint** (4 kHz mono PCM RMS energy + zero-crossing rate envelope via `ffmpeg`, detecting duplicates even when renamed or re-encoded!)
    3. **Both (Recommended)**
  - **Batch Multi-Select Deletion:** Select multiple songs in Local Downloads (`X`) or inside the Duplicate Manager (`Space` / `A`) and delete them in one batch — cleanly releasing any Windows/OS audio file lock before removal and freeing all `#Numbers` for reuse.
  - **Auto-Filter ON/OFF Toggle:** When turned **ON**, automatically scans after every Library Refresh or Download and prompts for your consent before deleting detected duplicates.
- **Full Playlist Search & Smart Choice Prompt:** Download entire playlists at once, or press `D` on a single track inside a playlist to choose between **This Song Only** or **Full Playlist at Once**.

---

## 🛠️ Setup & Installation Guide

### Prerequisites
- **Python 3.10+** ([python.org](https://www.python.org/downloads/))
- Internet connection on first run (for automatic dependency setup & YouTube access)

### Option 1: Plug-and-Play (Recommended — Auto-Installs Everything)

1. **Clone or Download:**
   ```bash
   git clone https://github.com/tanujky/RedBeat-Elite.git
   cd RedBeat-Elite
   ```
2. **Launch Immediately:**
   - **Windows 11 / 10:** Double-click **`run_redbeat.bat`** or run:
     ```powershell
     python main.py
     ```
   - **macOS / Linux:**
     ```bash
     chmod +x run_redbeat.sh
     ./run_redbeat.sh
     ```
   On first launch, `bootstrap.py` automatically:
   - Detects your OS (`Windows`, `Darwin`, `Linux`) and architecture
   - Installs missing Python modules (`textual`, `yt-dlp`, `mutagen`, `ytmusicapi`, `pillow`, `requests`, `python-vlc`, `python-mpv`)
   - Checks for `ffmpeg` / `ffprobe` and `mpv` / `VLC`, attempting automatic installation via `winget` / `scoop` / `choco` (Windows), `brew` (macOS), or `apt` / `dnf` / `pacman` (Linux)

### Option 2: Manual Virtual Environment Setup

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

### Optional: Manual Media Tools Installation (if auto-install is skipped)
- **Windows:** `winget install Gyan.FFmpeg` and `winget install mpv.net` (or `VideoLAN.VLC`)
- **macOS:** `brew install ffmpeg mpv`
- **Ubuntu/Debian:** `sudo apt update && sudo apt install -y ffmpeg mpv`

---

## ⌨️ Keyboard Shortcuts & Controls

| Key / Control | Action |
|---|---|
| `1` / `2` / `3` / `4` | Switch tabs (`Search & Browse`, `YT Library`, `Local MP3s`, `Genres`) |
| `/` | Focus search / local filter box (`#num`, date, title, artist, genre) |
| `Enter` | Play / stream selected track or open selected playlist/album |
| `Space` | Play / Pause |
| `P` / `N` | Previous / Next track in queue |
| `←` / `→` or click seek bar | Seek `-5s` / `+5s` or jump to timestamp |
| `D` | Download MP3 (checks if already downloaded; asks Song vs. Full Playlist) |
| `X` | Toggle multi-select checkbox on local tracks for batch deletion |
| `F` | Open Duplicate & Sound Wave Filter (`Name + Time` / `Sound Wave` / `Both`) |
| `Del` | Permanently delete highlighted or batch-selected local MP3(s) (frees `#number`) |
| `L` | Cycle Loop mode (`OFF` → `ALL` → `ONE`) |
| `+` / `-` | Volume Up / Down |
| `Ctrl+L` | Open Account Login / Guest Mode modal |
| `Ctrl+Q` | Quit RedBeat Elite |

---

## 📁 Project Structure

```text
RedBeat-Elite/
├── bootstrap.py            # Plug-and-play cross-OS dependency & tool auto-installer
├── main.py                 # Entry point & Textual RedBeatApp (v2.0.0)
├── requirements.txt        # Python dependencies
├── pyproject.toml          # Project metadata & CLI entry points
├── run_redbeat.bat         # Windows one-click launcher
├── run_redbeat.sh          # macOS / Linux launcher
├── core/
│   ├── dedup.py            # Exact Name+Time & Sound Wave fingerprint duplicate engine
│   ├── env_check.py        # Cross-OS startup checks & UTF-8 console setup
│   ├── models.py           # Track models, path helpers & genre auto-categorizer
│   ├── youtube_client.py   # yt-dlp & ytmusicapi search, auth, charts & streams
│   ├── downloader.py       # Background MP3 queue, FFmpeg, ID3v2.4 & waveform hashing
│   ├── player.py           # mpv / VLC / ffplay audio engine & safe handle release
│   └── library.py          # SQLite library, reusable #number pool, dates & batch delete
└── ui/
    ├── theme.tcss          # Responsive Crimson & Obsidian Textual stylesheet
    ├── widgets.py          # 5s SplashScreen, Header, PlayerBar, Dedup & Choice Modals
    └── cover_art.py        # 24-bit RGB Unicode half-block album art renderer
```

---

## 🗂️ Versioning & Backup

- **Version 1.0.0** is preserved on branch `v1-backup` and tag `v1.0.0` in [tanujky/RedBeat](https://github.com/tanujky/RedBeat).
- **Version 2.0.0 (`RedBeat Elite`)** introduces plug-and-play cross-OS auto-installation, 5-second startup splash, sequential reusable `#numbering`, download date tracking, in-built Name+Time and Sound Wave duplicate filtering, batch multi-select deletion, Auto-Filter consent mode, and refined responsive UI.

---

## 👤 Author & Public Insights

**Created by Dr. Tanuj Kumar Yadav**  
- **Organization / Brand:** `TKYLabs.in`  
- **Public Insights & Contact Email:** [tkylabs.in@gmail.com](mailto:tkylabs.in@gmail.com)

---

## 📄 License

Licensed under the **MIT License** — see [LICENSE](LICENSE).
