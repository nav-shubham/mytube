# MyTube — Personal YouTube Feed

A fast, lightweight, distraction-free YouTube client that displays videos **only** from channels you explicitly choose. 

- **Zero Algorithmic Clutter**: No home page recommendations, no trending feed, no unrelated rabbit holes.
- **Official IFrame Playback**: Embedded playback with playback position memory, automatic watch-state tracking, and seamless fallback for un-embeddable videos.
- **Shorts Filtering**: Shorts are hidden by default and easily toggled on.
- **Quota-Friendly**: Uses minimal YouTube Data API v3 units (channels list & playlist uploads, strictly avoiding 100-unit search endpoints).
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

## 📺 Adding Channels

1. Click **Channels** in the top navigation or go to [`/channels`](http://127.0.0.1:5000/channels).
2. Enter any of the following formats:
   - Handle: `@mkbhd` or `mkbhd`
   - Handle URL: `https://www.youtube.com/@mkbhd`
   - Channel URL: `https://www.youtube.com/channel/UCBJycsmduvYEL83R_U4JriQ`
   - Channel ID: `UCBJycsmduvYEL83R_U4JriQ`
3. Optional: Assign a group (e.g. `Tech`, `Science`, `Gaming`) and set maximum initial videos to sync (default: 200).
4. Click **+ Add Channel**. The app resolves the channel, starts an initial background sync, and updates your feed.

---

## ✨ Features

- **Home Feed (`/`)**:
  - Responsive thumbnail grid sorted by newest first.
  - Duration badges, live stream indicators, and short indicators.
  - Watched dimming and red playback progress bar on thumbnails.
  - Hover quick actions: one-click **Watch Later** queue and **Mark Watched**.
  - Infinite scroll / Load More.
- **Sidebar & Grouping**:
  - Filter by "All Videos", "Watch Later", or by specific channels and custom groups.
- **Filter Controls**:
  - Filter by date: **All**, **Today**, **This Week**, **This Month**.
  - **Unwatched only** toggle.
  - **Show Shorts** toggle (off by default).
  - Search input with full-text search across titles.
- **Watch Page (`/watch/<id>`)**:
  - Official YouTube IFrame Player with `rel=0` and `modestbranding=1`.
  - Automatic progress tracking: saves position every 5s and resumes playback on next visit.
  - Auto-marks watched at 90% completed.
  - "More from this channel" and "Latest from my channels" sidebar (no YouTube algorithmic suggestions).
  - Un-embeddable videos show a clean notice with a direct "Open on YouTube" link.
- **Dark / Light Mode**:
  - System default with instant toggle, persisted across sessions in `localStorage`.
