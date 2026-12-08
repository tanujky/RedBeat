# ▶ RedBeat (`ytm-red-tui`)

**A Crimson & Obsidian Terminal User Interface (TUI) for searching, streaming, downloading, organizing, and playing YouTube & YouTube Music tracks as high-quality tagged MP3s.**

> **Created by Dr. Tanuj Kumar Yadav** — [TKYLabs.in](https://TKYLabs.in)  
> For public insights, collaboration, or feedback, contact: **tkylabs.in@gmail.com**

---

## ✨ Key Features

- **Bold Crimson & Obsidian TUI:** Built with `textual`, featuring a responsive layout (`#FF1E27` / `#E50914` / `#0D0D0D`), clickable tabs, interactive seek bar, and 24-bit RGB Unicode half-block (`▀`) album cover art rendered right in your terminal.
- **Zero-Friction Guest Mode:** Search songs, albums, playlists, and YouTube Music charts or Moods & Genres immediately with zero login required.
- **Optional YouTube Account Integration (`Ctrl+L`):**
  - One-click browser cookie extraction (`Chrome`, `Brave`, `Edge`, `Firefox`) via `yt-dlp`, or `ytmusicapi` `headers_auth.json` / `oauth.json` import.
  - Unlocks **Liked Songs**, **Saved & Created Playlists**, and **Listen History** inside the TUI, with one-click **Logout / Switch to Guest**.
- **Instant Live Streaming & MP3 Downloads:**
  - Press `Enter` to stream audio live via `mpv`, `vlc`, or `ffplay`.
  - Press `D` to download high-quality MP3s (`--audio-format mp3 --audio-quality 0`) in a non-blocking background queue with live `%`, `MB/s`, ETA, and conversion stages.
- **Automatic Genre Categorization & Full ID3v2.4 Tagging:**
  - Automatically categorizes songs and playlists (e.g., `Lo-Fi`, `Electronic`, `Hip-Hop`, `Bollywood & Desi`, `Pop`, `Rock`, `Classical`, `Jazz`, `R&B`, `Phonk`, `Synthwave`, `Workout`, `Ambient`, with `Uncategorized` fallback).
  - Embeds ID3v2.4 metadata (`TIT2`, `TPE1`, `TALB`, `TCON`, `TDRC`, `TRCK`, `COMM`) and cropped `600x600` square JPEG cover art (`APIC`) via `mutagen` and `Pillow`.
  - Saves cleanly into `%USERPROFILE%\Desktop\RedBeat_Music\<Genre>\<Artist> - <Title>.mp3`.
- **Full Playlist Search & Smart Download Choice:**
  - Search and open full playlists or download an entire playlist at once.
  - Selecting a single song from a playlist prompts whether to download **that song alone** or the **full playlist at once**.
- **Local Library & Safe Windows Deletion:**
  - Auto-indexes `%USERPROFILE%\Desktop\RedBeat_Music\` into `%USERPROFILE%\.redbeat\library.db`.
  - Deleting a currently playing MP3 (`Del`) cleanly stops playback and releases the Windows audio file handle before deleting from disk.

---

## 🛠️ Requirements & Setup (Windows 11)

1. **Python 3.10+**
2. **FFmpeg & FFprobe** (verified automatically on startup):
   ```powershell
   winget install Gyan.FFmpeg
   ```
3. **Audio Backend** (`mpv` or `VLC` recommended, or `ffplay` included with FFmpeg):
   ```powershell
   winget install mpv.net
   # or
   winget install VideoLAN.VLC
   ```
4. **Install Python Dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

---

## 🚀 Running RedBeat

Double-click **`run_redbeat.bat`** or run from Windows Terminal / PowerShell:

```powershell
python main.py
```

---

## ⌨️ Keyboard Shortcuts & Controls

| Key / Control | Action |
|---|---|
| `1` / `2` / `3` / `4` | Switch tabs (`Search & Browse`, `YT Library`, `Local MP3s`, `Genres & Playlists`) |
| `/` | Focus search / filter input |
| `Enter` | Play / stream selected track or open selected playlist/album |
| `Space` | Play / Pause |
| `P` / `N` | Previous / Next track in queue |
| `←` / `→` or click bar | Seek `-5s` / `+5s` or jump to position |
| `D` | Download selected track (or choose Song vs. Full Playlist) |
| `Del` | Permanently delete selected local MP3 (with confirmation modal) |
| `L` | Cycle Loop mode (`OFF` → `ALL` → `ONE`) |
| `+` / `-` | Volume Up / Down |
| `Ctrl+L` | Open Account Login / Guest Mode modal |
| `Ctrl+Q` | Quit RedBeat |

---

## 📁 Project Structure

```text
RedBeat/
├── main.py                 # Entry point & Textual RedBeatApp
├── requirements.txt        # Python dependencies
├── pyproject.toml          # Project & package metadata
├── run_redbeat.bat         # One-click Windows Terminal launcher
├── core/
│   ├── env_check.py        # Startup dependency, console UTF-8 & directory checks
│   ├── models.py           # Dataclasses, path helpers & genre auto-categorizer
│   ├── youtube_client.py   # yt-dlp & ytmusicapi search, auth, charts & streams
│   ├── downloader.py       # Background MP3 queue, FFmpeg conversion & ID3 tagging
│   ├── player.py           # mpv / VLC / ffplay playback engine & lock release
│   └── library.py          # Desktop scanner, SQLite song index & safe delete
└── ui/
    ├── theme.tcss          # Responsive Crimson & Obsidian Textual CSS
    ├── widgets.py          # Splash, Header, PlayerBar, Modals & Watermark bar
    └── cover_art.py        # 24-bit RGB Unicode half-block cover art renderer
```

---

## 👤 Author & Public Insights

**Created by Dr. Tanuj Kumar Yadav**  
- **Organization / Watermark:** `TKYLabs.in`  
- **Public Insights & Contact Email:** [tkylabs.in@gmail.com](mailto:tkylabs.in@gmail.com)

---

## 📄 License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.
