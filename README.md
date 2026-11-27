# MyTube — Personal YouTube Feed

A fast, lightweight, distraction-free YouTube client that displays videos **only** from channels, playlists, and single videos you explicitly choose. 

- **Zero Algorithmic Clutter**: No home page recommendations, no trending feed, no unrelated rabbit holes.
- **Three Ways to Add Content**: Channels, Playlists, or individual Saved Videos.
- **Official IFrame Playback**: Embedded playback with playback position memory, automatic watch-state tracking, playlist auto-advance queue, and seamless fallback for un-embeddable videos.
- **Shorts Filtering**: Shorts are hidden by default from channels and playlists, easily toggled on, and always accessible when added as single saved videos.
- **Quota-Friendly**: Uses minimal YouTube Data API v3 units (channels list, playlists list, & playlist items, strictly avoiding 100-unit search endpoints).
- **Offline & Graceful**: Operates gracefully on cached SQLite data when offline, if quota is reached, or when no API key is supplied.

---

## 🛠️ Stack

- **Backend**: Python 3.11+, [Flask](https://flask.palletsprojects.com/), SQLite (standard library `sqlite3`), `requests`, `python-dotenv`
- **Frontend**: Plain HTML5, CSS3, vanilla JavaScript (no build tools, no Node.js/npm dependencies)
- **Package & Environment Management**: [`uv`](https://github.com/astral-sh/uv)

---

## 🚀 Quick Start

### 1. Configure `.env`

Copy the provided `.env.example` to `.env`:

```bash
cp .env.example .env
```

Edit `.env` and supply your YouTube Data API v3 key:

```env
YOUTUBE_API_KEY=AIzaSy...
HOST=127.0.0.1
PORT=5000
REFRESH_MINUTES=60
SHORTS_MAX_SECONDS=60

# Background Backfill
BACKFILL_ENABLED=true
BACKFILL_PAGES_PER_BATCH=4
BACKFILL_DELAY_SECONDS=5
BACKFILL_BATCH_PAUSE_SECONDS=60
BACKFILL_DAILY_QUOTA=6000
```

> **Note**: If `YOUTUBE_API_KEY` is empty, the application still boots and serves cached videos, but will show an informative banner until a key is added.

### 2. Run the App

Use `uv` to automatically install dependencies and launch the server:

```bash
uv run app.py
```

Open your browser to:
[http://127.0.0.1:5000](http://127.0.0.1:5000)

*(To access from other devices on your local network, change `HOST=0.0.0.0` in `.env` and connect to `http://<your-pc-ip>:5000`.)*

---

## 📥 Adding Content

You can add content via the **Manage** page (`/channels`) or using the quick **"+"** button in the top navigation header:

1. **Smart Paste**:
   - Paste any YouTube link. The app automatically detects whether it's a **Channel**, **Playlist**, or **Video**.
   - If a link contains both a video and a playlist (e.g. `watch?v=...&list=...`), you are prompted to choose whether to add just the video or the entire playlist.
2. **Channels**:
   - Accepts: `@handle`, `youtube.com/@handle`, `youtube.com/channel/UC...`, or bare `UC...`.
   - Imports recent uploads up to the configured limit (default: 200).
3. **Playlists**:
   - Accepts: `youtube.com/playlist?list=PL...`, watch links with `&list=PL...`, or bare playlist IDs.
   - Imports all playlist videos without subscribing to the whole creator channel.
4. **Saved Single Videos**:
   - Accepts: `youtube.com/watch?v=...`, `youtu.be/...`, `youtube.com/shorts/...`, `youtube.com/embed/...`, or bare 11-character video IDs.
   - Shorts are allowed and exempt from the Shorts filter.

---

## ✨ Features

- **Home Feed (`/`)**:
  - Unified grid showing videos from all added channels, playlists, and saved videos.
  - Source filters: **All Sources**, **Channels**, **Playlists**, **Saved Videos**.
  - Duration badges, live stream indicators, and short indicators.
  - Watched dimming and red playback progress bar on thumbnails.
  - Hover quick actions: one-click **Watch Later** queue and **Mark Watched**.
  - Infinite scroll / Load More.
- **Sidebar Navigation**:
  - Filter by "All Videos", "Saved Videos", "Watch Later".
  - Collapsible **Playlists** section grouped by category.
  - Collapsible **Channels** section grouped by category.
- **Playlist Viewing & Queue**:
  - In feed: Playlist order by default, with toggle for newest first.
  - On watch page: Dedicated **Playlist Queue** panel with current track counter, Previous/Next navigation, and automatic playback transition to the next video when finished.
- **Filter Controls**:
  - Source filter: **All**, **Channels**, **Playlists**, **Saved**.
  - Date filter: **All Time**, **Today**, **This Week**, **This Month**.
  - **Unwatched only** toggle.
  - **Show Shorts** toggle.
  - Search input with full-text search across titles.
- **Watch Page (`/watch/<id>`)**:
  - Official YouTube IFrame Player with `rel=0` and `modestbranding=1`.
  - Automatic progress tracking: saves position every 5s and resumes playback on next visit.
  - Auto-marks watched at 90% completed.
  - "More from this channel" and "Latest from my channels" sidebar (strictly local, no external YouTube suggestions).
  - Un-embeddable videos show a clean notice with a direct "Open on YouTube" link.
- **Background Backfill (Complete Video History)**:
  - Gradually fetches the complete history of all your channels and playlists without consuming excessive quota.
  - Round-robin batching: fetches up to 4 pages (200 videos) per channel round, with configurable pauses.
  - Daily quota budget: capped at 6,000 units/day (resets midnight PT).
  - State persisted in database: survives server restarts and quota pauses without ever restarting from page 1.
  - Global status banner and per-channel progress bar with "Backfill now" priority queue button and Pause/Resume controls.
- **Dark / Light Mode**:
  - System default with instant toggle, persisted across sessions in `localStorage`.
