import sqlite3
import os
import re
import time
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Set

try:
    from zoneinfo import ZoneInfo
    PT_TZ = ZoneInfo("America/Los_Angeles")
except Exception:
    PT_TZ = timezone(timedelta(hours=-8))

DB_FILE = os.environ.get("DB_FILE", "mytube.db")

def get_pt_date_str() -> str:
    """Returns today's date formatted as YYYY-MM-DD in Pacific Time (YouTube API reset time zone)."""
    return datetime.now(PT_TZ).strftime("%Y-%m-%d")

def get_db_path() -> str:
    db_file = os.environ.get("DB_FILE", "mytube.db")
    if db_file == ":memory:":
        return ":memory:"
    if os.path.isabs(db_file):
        return db_file
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, db_file)

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn

def init_db():
    conn = get_db()
    with conn:
        # Channels table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                handle TEXT,
                thumbnail TEXT,
                uploads_playlist_id TEXT NOT NULL,
                group_name TEXT DEFAULT 'General',
                added_at TEXT NOT NULL,
                last_synced_at TEXT,
                max_videos INTEGER DEFAULT 200,
                backfill_status TEXT DEFAULT 'pending',
                backfill_next_page_token TEXT,
                backfill_fetched_count INTEGER DEFAULT 0,
                backfill_total_count INTEGER DEFAULT 0,
                backfill_last_run_at TEXT
            )
        """)

        # Playlists table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS playlists (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                channel_id TEXT,
                channel_title TEXT,
                thumbnail TEXT,
                group_name TEXT DEFAULT 'Playlists',
                added_at TEXT NOT NULL,
                last_synced_at TEXT,
                backfill_status TEXT DEFAULT 'pending',
                backfill_next_page_token TEXT,
                backfill_fetched_count INTEGER DEFAULT 0,
                backfill_total_count INTEGER DEFAULT 0,
                backfill_last_run_at TEXT
            )
        """)

        # Videos table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                channel_id TEXT NOT NULL,
                channel_title TEXT,
                title TEXT NOT NULL,
                description TEXT,
                thumbnail TEXT,
                published_at TEXT NOT NULL,
                duration_seconds INTEGER DEFAULT 0,
                embeddable INTEGER DEFAULT 1,
                live_status TEXT DEFAULT 'none',
                is_short INTEGER DEFAULT 0
            )
        """)

        # Playlist-Videos junction table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS playlist_videos (
                playlist_id TEXT NOT NULL,
                video_id TEXT NOT NULL,
                position INTEGER DEFAULT 0,
                PRIMARY KEY (playlist_id, video_id),
                FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Single Videos table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS single_videos (
                video_id TEXT PRIMARY KEY,
                group_name TEXT DEFAULT 'Saved',
                added_at TEXT NOT NULL,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Watch State table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS watch_state (
                video_id TEXT PRIMARY KEY,
                watched INTEGER DEFAULT 0,
                progress_seconds INTEGER DEFAULT 0,
                updated_at TEXT,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Watch Later table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS watch_later (
                video_id TEXT PRIMARY KEY,
                added_at TEXT NOT NULL,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Quota usage tracking table (resets daily at midnight Pacific Time)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS quota_usage (
                date TEXT PRIMARY KEY,
                units INTEGER DEFAULT 0
            )
        """)

        # Search Docs table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS search_docs (
                video_id TEXT PRIMARY KEY,
                title_norm TEXT NOT NULL,
                channel_norm TEXT NOT NULL,
                playlists_norm TEXT NOT NULL,
                desc_norm TEXT NOT NULL,
                embedding BLOB,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Synonyms table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS synonyms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term TEXT NOT NULL,
                alias TEXT NOT NULL,
                UNIQUE(term, alias)
            )
        """)

        # Saved Searches table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS saved_searches (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                query TEXT NOT NULL,
                filters TEXT,
                created_at TEXT NOT NULL
            )
        """)

        # Check for safe migrations:
        # 1. Add channel_title column if missing in videos
        col_info = [r["name"] for r in conn.execute("PRAGMA table_info(videos)").fetchall()]
        if "channel_title" not in col_info:
            try:
                conn.execute("ALTER TABLE videos ADD COLUMN channel_title TEXT")
            except Exception:
                pass

        # 2. Check if videos has an FK to channels; if so, migrate videos table to remove the FK constraint
        fk_list = conn.execute("PRAGMA foreign_key_list(videos)").fetchall()
        has_channel_fk = any(fk["table"] == "channels" for fk in fk_list)
        if has_channel_fk:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("""
                CREATE TABLE videos_new (
                    id TEXT PRIMARY KEY,
                    channel_id TEXT NOT NULL,
                    channel_title TEXT,
                    title TEXT NOT NULL,
                    description TEXT,
                    thumbnail TEXT,
                    published_at TEXT NOT NULL,
                    duration_seconds INTEGER DEFAULT 0,
                    embeddable INTEGER DEFAULT 1,
                    live_status TEXT DEFAULT 'none',
                    is_short INTEGER DEFAULT 0
                )
            """)
            conn.execute("""
                INSERT INTO videos_new (id, channel_id, channel_title, title, description, thumbnail, published_at, duration_seconds, embeddable, live_status, is_short)
                SELECT id, channel_id, channel_title, title, description, thumbnail, published_at, duration_seconds, embeddable, live_status, is_short FROM videos
            """)
            conn.execute("DROP TABLE videos")
            conn.execute("ALTER TABLE videos_new RENAME TO videos")
            conn.execute("PRAGMA foreign_keys = ON")

        # 3. Add backfill columns to channels if missing
        ch_cols = [r["name"] for r in conn.execute("PRAGMA table_info(channels)").fetchall()]
        for col_name, col_type in [
            ("backfill_status", "TEXT DEFAULT 'pending'"),
            ("backfill_next_page_token", "TEXT"),
            ("backfill_fetched_count", "INTEGER DEFAULT 0"),
            ("backfill_total_count", "INTEGER DEFAULT 0"),
            ("backfill_last_run_at", "TEXT")
        ]:
            if col_name not in ch_cols:
                try:
                    conn.execute(f"ALTER TABLE channels ADD COLUMN {col_name} {col_type}")
                except Exception:
                    pass

        conn.execute("UPDATE channels SET backfill_status = 'pending' WHERE backfill_status IS NULL")
        conn.execute("""
            UPDATE channels 
            SET backfill_fetched_count = (SELECT COUNT(*) FROM videos WHERE videos.channel_id = channels.id)
            WHERE backfill_fetched_count IS NULL OR backfill_fetched_count = 0
        """)

        # 4. Add backfill columns to playlists if missing
        pl_cols = [r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()]
        for col_name, col_type in [
            ("backfill_status", "TEXT DEFAULT 'pending'"),
            ("backfill_next_page_token", "TEXT"),
            ("backfill_fetched_count", "INTEGER DEFAULT 0"),
            ("backfill_total_count", "INTEGER DEFAULT 0"),
            ("backfill_last_run_at", "TEXT")
        ]:
            if col_name not in pl_cols:
                try:
                    conn.execute(f"ALTER TABLE playlists ADD COLUMN {col_name} {col_type}")
                except Exception:
                    pass

        conn.execute("UPDATE playlists SET backfill_status = 'pending' WHERE backfill_status IS NULL")
        conn.execute("""
            UPDATE playlists 
            SET backfill_fetched_count = (SELECT COUNT(*) FROM playlist_videos WHERE playlist_videos.playlist_id = playlists.id)
            WHERE backfill_fetched_count IS NULL OR backfill_fetched_count = 0
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_channel_published ON videos(channel_id, published_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_published ON videos(published_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_is_short ON videos(is_short)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_watch_state_watched ON watch_state(watched)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_watch_later_added ON watch_later(added_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_playlist_videos_pos ON playlist_videos(playlist_id, position ASC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_single_videos_added ON single_videos(added_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_channels_backfill ON channels(backfill_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_playlists_backfill ON playlists(backfill_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_search_docs_video ON search_docs(video_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_synonyms_term ON synonyms(term)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_saved_searches_created ON saved_searches(created_at DESC)")

        # FTS5 Setup for videos
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS videos_fts USING fts5(id UNINDEXED, title, content='videos', content_rowid='rowid')")
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS videos_ai AFTER INSERT ON videos BEGIN
                    INSERT INTO videos_fts(rowid, id, title) VALUES (new.rowid, new.id, new.title);
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS videos_ad AFTER DELETE ON videos BEGIN
                    INSERT INTO videos_fts(videos_fts, rowid, id, title) VALUES('delete', old.rowid, old.id, old.title);
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS videos_au AFTER UPDATE ON videos BEGIN
                    INSERT INTO videos_fts(videos_fts, rowid, id, title) VALUES('delete', old.rowid, old.id, old.title);
                    INSERT INTO videos_fts(rowid, id, title) VALUES (new.rowid, new.id, new.title);
                END;
            """)
        except sqlite3.OperationalError:
            pass

        # FTS5 Setup for search_docs
        try:
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS search_docs_fts USING fts5(
                    video_id UNINDEXED,
                    title_norm,
                    channel_norm,
                    playlists_norm,
                    desc_norm,
                    content='search_docs',
                    content_rowid='rowid'
                )
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS search_docs_ai AFTER INSERT ON search_docs BEGIN
                    INSERT INTO search_docs_fts(rowid, video_id, title_norm, channel_norm, playlists_norm, desc_norm)
                    VALUES (new.rowid, new.video_id, new.title_norm, new.channel_norm, new.playlists_norm, new.desc_norm);
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS search_docs_ad AFTER DELETE ON search_docs BEGIN
                    INSERT INTO search_docs_fts(search_docs_fts, rowid, video_id, title_norm, channel_norm, playlists_norm, desc_norm)
                    VALUES('delete', old.rowid, old.video_id, old.title_norm, old.channel_norm, old.playlists_norm, old.desc_norm);
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS search_docs_au AFTER UPDATE ON search_docs BEGIN
                    INSERT INTO search_docs_fts(search_docs_fts, rowid, video_id, title_norm, channel_norm, playlists_norm, desc_norm)
                    VALUES('delete', old.rowid, old.video_id, old.title_norm, old.channel_norm, old.playlists_norm, old.desc_norm);
                    INSERT INTO search_docs_fts(rowid, video_id, title_norm, channel_norm, playlists_norm, desc_norm)
                    VALUES (new.rowid, new.video_id, new.title_norm, new.channel_norm, new.playlists_norm, new.desc_norm);
                END;
            """)
        except sqlite3.OperationalError:
            pass

        # Seed default synonyms
        default_synonyms = [
            ("gst", "goods and services tax"),
            ("goods and services tax", "gst"),
            ("tds", "tax deducted at source"),
            ("tax deducted at source", "tds"),
            ("tcs", "tax collected at source"),
            ("tax collected at source", "tcs"),
            ("itr", "income tax return"),
            ("income tax return", "itr"),
            ("sa", "standard on auditing"),
            ("standards on auditing", "sa"),
            ("ind as", "indas"),
            ("indas", "ind as"),
            ("scmpe", "strategic cost management and performance evaluation"),
            ("scmpe", "costing"),
            ("costing", "scmpe"),
            ("dt", "direct tax"),
            ("direct tax", "dt"),
            ("idt", "indirect tax"),
            ("indirect tax", "idt"),
            ("fr", "financial reporting"),
            ("financial reporting", "fr"),
            ("afm", "advanced financial management"),
            ("afm", "audit"),
            ("rtp", "revision test paper"),
            ("mtp", "mock test paper"),
            ("pyq", "past year questions"),
            ("kar", "tax"),
            ("tax", "kar"),
            ("hisab", "accounts"),
            ("accounts", "hisab"),
            ("khata", "ledger"),
            ("ledger", "khata"),
            ("eway", "e-way"),
            ("e-way", "eway"),
            ("eway bill", "e-way bill"),
            ("tally prime", "tallyprime"),
            ("tallyprime", "tally prime"),
            ("audti", "audit"),
            ("deprecation", "depreciation"),
            ("reconcilation", "reconciliation"),
            ("gyan", "gyaan"),
            ("gyaan", "gnan"),
            ("gnan", "gyan"),
            ("sutra", "sootra"),
            ("sootra", "sutra")
        ]
        for term, alias in default_synonyms:
            conn.execute("INSERT OR IGNORE INTO synonyms (term, alias) VALUES (?, ?)", (term, alias))

    conn.close()

# Quota tracking
def record_quota_usage(units: int, date_str: Optional[str] = None):
    d = date_str or get_pt_date_str()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT INTO quota_usage (date, units) VALUES (?, ?)
                ON CONFLICT(date) DO UPDATE SET units = units + excluded.units
            """, (d, units))
    finally:
        conn.close()

def get_today_quota_usage(date_str: Optional[str] = None) -> int:
    d = date_str or get_pt_date_str()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT units FROM quota_usage WHERE date = ?", (d,))
        row = cur.fetchone()
        return row[0] if row else 0
    finally:
        conn.close()

# Cleanup orphaned videos
def cleanup_orphaned_videos():
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                DELETE FROM videos 
                WHERE channel_id NOT IN (SELECT id FROM channels)
                  AND id NOT IN (SELECT video_id FROM playlist_videos)
                  AND id NOT IN (SELECT video_id FROM single_videos)
            """)
    finally:
        conn.close()

# Channel operations
def get_channels() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                c.*,
                COUNT(v.id) AS video_count,
                SUM(CASE WHEN ws.watched = 1 THEN 0 ELSE 1 END) AS unwatched_count
            FROM channels c
            LEFT JOIN videos v ON c.id = v.channel_id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            GROUP BY c.id
            ORDER BY c.title COLLATE NOCASE ASC
        """)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def get_channel(channel_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM channels WHERE id = ?", (channel_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def add_channel(channel_id: str, title: str, handle: str, thumbnail: str,
                uploads_playlist_id: str, group_name: str = "General", max_videos: int = 200) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT INTO channels (id, title, handle, thumbnail, uploads_playlist_id, group_name, added_at, max_videos, backfill_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    handle=excluded.handle,
                    thumbnail=excluded.thumbnail,
                    uploads_playlist_id=excluded.uploads_playlist_id,
                    group_name=COALESCE(channels.group_name, excluded.group_name)
            """, (channel_id, title, handle, thumbnail, uploads_playlist_id, group_name or "General", now, max_videos))
        return get_channel(channel_id) # type: ignore
    finally:
        conn.close()

def update_channel(channel_id: str, group_name: Optional[str] = None, 
                   max_videos: Optional[int] = None, last_synced_at: Optional[str] = None) -> bool:
    conn = get_db()
    try:
        fields = []
        params = []
        if group_name is not None:
            fields.append("group_name = ?")
            params.append(group_name)
        if max_videos is not None:
            fields.append("max_videos = ?")
            params.append(max_videos)
        if last_synced_at is not None:
            fields.append("last_synced_at = ?")
            params.append(last_synced_at)
        
        if not fields:
            return False
            
        params.append(channel_id)
        query = f"UPDATE channels SET {', '.join(fields)} WHERE id = ?"
        with conn:
            cur = conn.execute(query, params)
            return cur.rowcount > 0
    finally:
        conn.close()

def delete_channel(channel_id: str) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
            if cur.rowcount > 0:
                conn.execute("""
                    DELETE FROM videos 
                    WHERE channel_id = ?
                      AND id NOT IN (SELECT video_id FROM playlist_videos)
                      AND id NOT IN (SELECT video_id FROM single_videos)
                """, (channel_id,))
                return True
            return False
    finally:
        conn.close()

def get_channel_existing_video_ids(channel_id: str) -> Set[str]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM videos WHERE channel_id = ?", (channel_id,))
        return {row[0] for row in cur.fetchall()}
    finally:
        conn.close()

# Playlist operations
def get_playlists() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                p.*,
                COUNT(pv.video_id) AS video_count,
                SUM(CASE WHEN ws.watched = 1 THEN 0 ELSE 1 END) AS unwatched_count
            FROM playlists p
            LEFT JOIN playlist_videos pv ON p.id = pv.playlist_id
            LEFT JOIN videos v ON pv.video_id = v.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            GROUP BY p.id
            ORDER BY p.title COLLATE NOCASE ASC
        """)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def get_playlist(playlist_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def add_playlist(playlist_id: str, title: str, channel_id: str, channel_title: str,
                 thumbnail: str, group_name: str = "Playlists") -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT INTO playlists (id, title, channel_id, channel_title, thumbnail, group_name, added_at, backfill_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    channel_id=excluded.channel_id,
                    channel_title=excluded.channel_title,
                    thumbnail=excluded.thumbnail,
                    group_name=COALESCE(playlists.group_name, excluded.group_name)
            """, (playlist_id, title, channel_id, channel_title, thumbnail, group_name or "Playlists", now))
        return get_playlist(playlist_id) # type: ignore
    finally:
        conn.close()

def update_playlist(playlist_id: str, group_name: Optional[str] = None, last_synced_at: Optional[str] = None) -> bool:
    conn = get_db()
    try:
        fields = []
        params = []
        if group_name is not None:
            fields.append("group_name = ?")
            params.append(group_name)
        if last_synced_at is not None:
            fields.append("last_synced_at = ?")
            params.append(last_synced_at)
        if not fields:
            return False
        params.append(playlist_id)
        with conn:
            cur = conn.execute(f"UPDATE playlists SET {', '.join(fields)} WHERE id = ?", params)
            return cur.rowcount > 0
    finally:
        conn.close()

def delete_playlist(playlist_id: str) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
            if cur.rowcount > 0:
                conn.execute("""
                    DELETE FROM videos 
                    WHERE channel_id NOT IN (SELECT id FROM channels)
                      AND id NOT IN (SELECT video_id FROM playlist_videos)
                      AND id NOT IN (SELECT video_id FROM single_videos)
                """)
                return True
            return False
    finally:
        conn.close()

def get_playlist_existing_video_ids(playlist_id: str) -> Set[str]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT video_id FROM playlist_videos WHERE playlist_id = ?", (playlist_id,))
        return {row[0] for row in cur.fetchall()}
    finally:
        conn.close()

def sync_playlist_videos(playlist_id: str, video_dicts_with_pos: List[Dict[str, Any]], full_sync: bool = False):
    if not video_dicts_with_pos:
        return
    upsert_videos(video_dicts_with_pos)
    conn = get_db()
    try:
        with conn:
            if full_sync:
                new_vids = {v["id"] for v in video_dicts_with_pos}
                cur = conn.execute("SELECT video_id FROM playlist_videos WHERE playlist_id = ?", (playlist_id,))
                existing_p_vids = {r[0] for r in cur.fetchall()}
                removed_vids = existing_p_vids - new_vids
                if removed_vids:
                    conn.executemany(
                        "DELETE FROM playlist_videos WHERE playlist_id = ? AND video_id = ?",
                        [(playlist_id, vid) for vid in removed_vids]
                    )

            for v in video_dicts_with_pos:
                conn.execute("""
                    INSERT INTO playlist_videos (playlist_id, video_id, position)
                    VALUES (?, ?, ?)
                    ON CONFLICT(playlist_id, video_id) DO UPDATE SET position = excluded.position
                """, (playlist_id, v["id"], v.get("position", 0)))
                
        if full_sync:
            cleanup_orphaned_videos()
    finally:
        conn.close()

def get_playlist_queue(playlist_id: str) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                v.id,
                v.title,
                v.thumbnail,
                v.duration_seconds,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                pv.position,
                COALESCE(ws.watched, 0) AS watched
            FROM playlist_videos pv
            JOIN videos v ON pv.video_id = v.id
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            WHERE pv.playlist_id = ?
            ORDER BY pv.position ASC, v.published_at ASC
        """, (playlist_id,))
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

# Single (Saved) Videos operations
def add_single_video(video_dict: Dict[str, Any], group_name: str = "Saved") -> Dict[str, Any]:
    upsert_videos([video_dict])
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT INTO single_videos (video_id, group_name, added_at)
                VALUES (?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET group_name = excluded.group_name
            """, (video_dict["id"], group_name or "Saved", now))
        return get_video(video_dict["id"]) # type: ignore
    finally:
        conn.close()

def get_single_videos() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                v.*,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                c.handle AS channel_handle,
                sv.group_name AS saved_group,
                sv.added_at AS saved_at,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM single_videos sv
            JOIN videos v ON sv.video_id = v.id
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            ORDER BY sv.added_at DESC
        """)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def remove_single_video(video_id: str) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM single_videos WHERE video_id = ?", (video_id,))
            if cur.rowcount > 0:
                conn.execute("""
                    DELETE FROM videos 
                    WHERE id = ?
                      AND channel_id NOT IN (SELECT id FROM channels)
                      AND id NOT IN (SELECT video_id FROM playlist_videos)
                """, (video_id,))
                return True
            return False
    finally:
        conn.close()

# Video operations
def upsert_videos(video_dicts: List[Dict[str, Any]]) -> int:
    if not video_dicts:
        return 0
    conn = get_db()
    try:
        inserted_count = 0
        with conn:
            for v in video_dicts:
                cur = conn.execute("""
                    INSERT INTO videos (id, channel_id, channel_title, title, description, thumbnail, published_at, duration_seconds, embeddable, live_status, is_short)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        channel_id=COALESCE(excluded.channel_id, videos.channel_id),
                        channel_title=COALESCE(excluded.channel_title, videos.channel_title),
                        title=excluded.title,
                        description=excluded.description,
                        thumbnail=excluded.thumbnail,
                        published_at=excluded.published_at,
                        duration_seconds=excluded.duration_seconds,
                        embeddable=excluded.embeddable,
                        live_status=excluded.live_status,
                        is_short=excluded.is_short
                """, (
                    v["id"], v["channel_id"], v.get("channel_title", ""), v["title"], v.get("description", ""),
                    v.get("thumbnail", ""), v["published_at"], v.get("duration_seconds", 0),
                    v.get("embeddable", 1), v.get("live_status", "none"), v.get("is_short", 0)
                ))
                inserted_count += cur.rowcount
        return inserted_count
    finally:
        conn.close()

def get_videos(channel_id: Optional[str] = None,
               playlist_id: Optional[str] = None,
               group_name: Optional[str] = None,
               source: Optional[str] = None,
               saved_only: bool = False,
               unwatched_only: bool = False,
               include_shorts: bool = False,
               date_range: Optional[str] = None,
               search_query: Optional[str] = None,
               watch_later_only: bool = False,
               sort: Optional[str] = None,
               page: int = 1,
               limit: int = 30) -> Dict[str, Any]:
    conn = get_db()
    try:
        conditions = ["1=1"]
        params: List[Any] = []

        # Source filtering
        source_clean = (source or "").strip().lower()
        if source_clean in ("channels", "channel"):
            conditions.append("v.channel_id IN (SELECT id FROM channels)")
        elif source_clean in ("playlists", "playlist"):
            conditions.append("v.id IN (SELECT video_id FROM playlist_videos)")
        elif source_clean in ("saved", "single") or saved_only:
            conditions.append("v.id IN (SELECT video_id FROM single_videos)")
        elif not channel_id and not playlist_id and not watch_later_only:
            conditions.append("""(
                v.channel_id IN (SELECT id FROM channels)
                OR v.id IN (SELECT video_id FROM playlist_videos)
                OR v.id IN (SELECT video_id FROM single_videos)
            )""")

        if channel_id:
            conditions.append("v.channel_id = ?")
            params.append(channel_id)

        if playlist_id:
            conditions.append("v.id IN (SELECT video_id FROM playlist_videos WHERE playlist_id = ?)")
            params.append(playlist_id)

        if group_name:
            conditions.append("(c.group_name = ? OR v.id IN (SELECT sv.video_id FROM single_videos sv WHERE sv.group_name = ?) OR v.id IN (SELECT pv.video_id FROM playlist_videos pv JOIN playlists pl ON pv.playlist_id = pl.id WHERE pl.group_name = ?))")
            params.extend([group_name, group_name, group_name])

        if not include_shorts and source_clean not in ("saved", "single") and not saved_only:
            conditions.append("(v.is_short = 0 OR v.id IN (SELECT video_id FROM single_videos))")

        if unwatched_only:
            conditions.append("(ws.watched IS NULL OR ws.watched = 0)")

        if watch_later_only:
            conditions.append("wl.video_id IS NOT NULL")

        if date_range and date_range.lower() != "all":
            now = datetime.now(timezone.utc)
            if date_range.lower() == "today":
                cutoff = (now - timedelta(days=1)).isoformat()
            elif date_range.lower() == "week":
                cutoff = (now - timedelta(days=7)).isoformat()
            elif date_range.lower() == "month":
                cutoff = (now - timedelta(days=30)).isoformat()
            else:
                cutoff = None
            if cutoff:
                conditions.append("v.published_at >= ?")
                params.append(cutoff)

        # Text search handling
        if search_query and search_query.strip():
            sq = search_query.strip()
            clean_tokens = [tok for tok in re.findall(r'\w+', sq) if tok]
            use_like = True
            if clean_tokens:
                try:
                    fts_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='videos_fts'").fetchone()
                    if fts_check:
                        fts_expr = " AND ".join([f'"{tok}"*' for tok in clean_tokens])
                        conditions.append("v.id IN (SELECT id FROM videos_fts WHERE videos_fts MATCH ?)")
                        params.append(fts_expr)
                        use_like = False
                except Exception:
                    use_like = True

            if use_like and clean_tokens:
                for tok in clean_tokens:
                    conditions.append("v.title LIKE ?")
                    params.append(f"%{tok}%")

        where_clause = " AND ".join(conditions)
        offset = max(0, (page - 1) * limit)

        count_query = f"""
            SELECT COUNT(DISTINCT v.id) 
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            LEFT JOIN single_videos sv ON v.id = sv.video_id
            WHERE {where_clause}
        """
        total = conn.execute(count_query, params).fetchone()[0]

        # Sorting
        if watch_later_only:
            order_by = "wl.added_at DESC"
        elif source_clean in ("saved", "single") or saved_only:
            order_by = "sv.added_at DESC"
        elif playlist_id:
            if sort == "newest":
                order_by = "v.published_at DESC"
            elif sort == "oldest":
                order_by = "v.published_at ASC"
            else:
                order_by = "pv.position ASC, v.published_at DESC"
        else:
            order_by = "v.published_at DESC"

        playlist_join = ""
        select_params = list(params)
        if playlist_id:
            playlist_join = "LEFT JOIN playlist_videos pv ON (v.id = pv.video_id AND pv.playlist_id = ?)"
            select_params.append(playlist_id)
        else:
            playlist_join = "LEFT JOIN playlist_videos pv ON (1=0)"

        select_query = f"""
            SELECT 
                v.*,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                c.handle AS channel_handle,
                c.thumbnail AS channel_thumbnail,
                c.group_name AS channel_group,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later,
                CASE WHEN sv.video_id IS NOT NULL THEN 1 ELSE 0 END AS is_saved,
                pv.position AS playlist_position
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            LEFT JOIN single_videos sv ON v.id = sv.video_id
            {playlist_join}
            WHERE {where_clause}
            ORDER BY {order_by}
            LIMIT ? OFFSET ?
        """
        cur = conn.execute(select_query, select_params + [limit, offset])
        videos = [dict(row) for row in cur.fetchall()]

        return {
            "videos": videos,
            "total": total,
            "page": page,
            "limit": limit,
            "has_more": (offset + len(videos)) < total
        }
    finally:
        conn.close()

def get_video(video_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                v.*,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                c.handle AS channel_handle,
                c.thumbnail AS channel_thumbnail,
                c.group_name AS channel_group,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later,
                CASE WHEN sv.video_id IS NOT NULL THEN 1 ELSE 0 END AS is_saved
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            LEFT JOIN single_videos sv ON v.id = sv.video_id
            WHERE v.id = ?
        """, (video_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def get_more_from_channel(channel_id: str, exclude_video_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                v.*,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                c.handle AS channel_handle,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            WHERE v.channel_id = ? AND v.id != ? AND v.is_short = 0
            ORDER BY v.published_at DESC
            LIMIT ?
        """, (channel_id, exclude_video_id, limit))
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def get_latest_from_my_channels(exclude_video_id: str, exclude_channel_id: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        params: List[Any] = [exclude_video_id]
        channel_cond = ""
        if exclude_channel_id:
            channel_cond = "AND v.channel_id != ?"
            params.append(exclude_channel_id)
        params.append(limit)
        
        cur.execute(f"""
            SELECT 
                v.*,
                COALESCE(c.title, v.channel_title, 'Unknown Channel') AS channel_title,
                c.handle AS channel_handle,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            WHERE v.id != ? {channel_cond} AND v.is_short = 0
            ORDER BY v.published_at DESC
            LIMIT ?
        """, params)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

# Watch state
def set_watch_state(video_id: str, watched: Optional[bool] = None, progress_seconds: Optional[int] = None) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("SELECT watched, progress_seconds FROM watch_state WHERE video_id = ?", (video_id,))
            row = cur.fetchone()
            if row:
                current_watched = row["watched"]
                current_progress = row["progress_seconds"]
                new_watched = int(watched) if watched is not None else current_watched
                new_progress = progress_seconds if progress_seconds is not None else current_progress
                conn.execute("""
                    UPDATE watch_state 
                    SET watched = ?, progress_seconds = ?, updated_at = ?
                    WHERE video_id = ?
                """, (new_watched, new_progress, now, video_id))
            else:
                new_watched = int(watched) if watched is not None else 0
                new_progress = progress_seconds if progress_seconds is not None else 0
                conn.execute("""
                    INSERT INTO watch_state (video_id, watched, progress_seconds, updated_at)
                    VALUES (?, ?, ?, ?)
                """, (video_id, new_watched, new_progress, now))
        return {"video_id": video_id, "watched": new_watched, "progress_seconds": new_progress, "updated_at": now}
    finally:
        conn.close()

# Watch later
def add_watch_later(video_id: str) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT OR IGNORE INTO watch_later (video_id, added_at)
                VALUES (?, ?)
            """, (video_id, now))
            return True
    finally:
        conn.close()

def remove_watch_later(video_id: str) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM watch_later WHERE video_id = ?", (video_id,))
            return cur.rowcount > 0
    finally:
        conn.close()

# ----------------- BACKFILL DATABASE OPERATIONS ----------------- #

def get_pending_backfill_targets() -> List[Dict[str, Any]]:
    """Returns all channels and playlists that still have backfill work pending or in progress."""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                'channel' AS type,
                id,
                title,
                uploads_playlist_id AS playlist_id,
                group_name,
                backfill_status,
                backfill_next_page_token,
                COALESCE(backfill_fetched_count, 0) AS backfill_fetched_count,
                COALESCE(backfill_total_count, 0) AS backfill_total_count,
                backfill_last_run_at
            FROM channels
            WHERE backfill_status != 'done'
            ORDER BY 
                CASE WHEN backfill_status = 'running' THEN 0 WHEN backfill_status = 'pending' THEN 1 ELSE 2 END,
                COALESCE(backfill_last_run_at, '') ASC
        """)
        channels = [dict(r) for r in cur.fetchall()]

        cur.execute("""
            SELECT 
                'playlist' AS type,
                id,
                title,
                id AS playlist_id,
                group_name,
                backfill_status,
                backfill_next_page_token,
                COALESCE(backfill_fetched_count, 0) AS backfill_fetched_count,
                COALESCE(backfill_total_count, 0) AS backfill_total_count,
                backfill_last_run_at
            FROM playlists
            WHERE backfill_status != 'done'
            ORDER BY 
                CASE WHEN backfill_status = 'running' THEN 0 WHEN backfill_status = 'pending' THEN 1 ELSE 2 END,
                COALESCE(backfill_last_run_at, '') ASC
        """)
        playlists = [dict(r) for r in cur.fetchall()]

        return channels + playlists
    finally:
        conn.close()

def update_backfill_progress(target_type: str, target_id: str, status: str,
                             next_page_token: Optional[str] = None,
                             fetched_count_delta: int = 0,
                             total_count: Optional[int] = None) -> bool:
    table = "channels" if target_type == "channel" else "playlists"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            fields = ["backfill_status = ?", "backfill_last_run_at = ?"]
            params = [status, now]

            if next_page_token is not None or status == "done":
                fields.append("backfill_next_page_token = ?")
                params.append(next_page_token if status != "done" else None)

            if fetched_count_delta != 0:
                fields.append("backfill_fetched_count = COALESCE(backfill_fetched_count, 0) + ?")
                params.append(fetched_count_delta)

            if total_count is not None and total_count > 0:
                fields.append("backfill_total_count = ?")
                params.append(total_count)

            params.append(target_id)
            cur = conn.execute(f"UPDATE {table} SET {', '.join(fields)} WHERE id = ?", params)
            return cur.rowcount > 0
    finally:
        conn.close()

def reset_target_backfill(target_type: str, target_id: str) -> bool:
    table = "channels" if target_type == "channel" else "playlists"
    conn = get_db()
    try:
        with conn:
            cur = conn.execute(f"UPDATE {table} SET backfill_status = 'pending' WHERE id = ?", (target_id,))
            return cur.rowcount > 0
    finally:
        conn.close()

def get_backfill_summary() -> Dict[str, Any]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT 
                COUNT(*) AS total_channels,
                SUM(CASE WHEN backfill_status = 'done' THEN 1 ELSE 0 END) AS done_channels,
                SUM(COALESCE(backfill_fetched_count, 0)) AS total_channel_videos_fetched,
                SUM(COALESCE(backfill_total_count, 0)) AS total_channel_videos
            FROM channels
        """)
        ch_stats = dict(cur.fetchone())

        cur.execute("""
            SELECT 
                COUNT(*) AS total_playlists,
                SUM(CASE WHEN backfill_status = 'done' THEN 1 ELSE 0 END) AS done_playlists,
                SUM(COALESCE(backfill_fetched_count, 0)) AS total_playlist_videos_fetched,
                SUM(COALESCE(backfill_total_count, 0)) AS total_playlist_videos
            FROM playlists
        """)
        pl_stats = dict(cur.fetchone())

        today_quota = get_today_quota_usage()

        total_items = (ch_stats["total_channels"] or 0) + (pl_stats["total_playlists"] or 0)
        done_items = (ch_stats["done_channels"] or 0) + (pl_stats["done_playlists"] or 0)

        return {
            "channels": ch_stats,
            "playlists": pl_stats,
            "total_items": total_items,
            "done_items": done_items,
            "quota_used_today": today_quota
        }
    finally:
        conn.close()

# ----------------- SEARCH & SYNONYMS OPERATIONS ----------------- #

def upsert_search_doc(video_id: str, title_norm: str, channel_norm: str,
                      playlists_norm: str, desc_norm: str, embedding: Optional[bytes] = None) -> bool:
    conn = get_db()
    try:
        with conn:
            if embedding is not None:
                conn.execute("""
                    INSERT INTO search_docs (video_id, title_norm, channel_norm, playlists_norm, desc_norm, embedding)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        title_norm = excluded.title_norm,
                        channel_norm = excluded.channel_norm,
                        playlists_norm = excluded.playlists_norm,
                        desc_norm = excluded.desc_norm,
                        embedding = excluded.embedding
                """, (video_id, title_norm, channel_norm, playlists_norm, desc_norm, embedding))
            else:
                conn.execute("""
                    INSERT INTO search_docs (video_id, title_norm, channel_norm, playlists_norm, desc_norm)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        title_norm = excluded.title_norm,
                        channel_norm = excluded.channel_norm,
                        playlists_norm = excluded.playlists_norm,
                        desc_norm = excluded.desc_norm
                """, (video_id, title_norm, channel_norm, playlists_norm, desc_norm))
            return True
    finally:
        conn.close()

def get_search_doc(video_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT video_id, title_norm, channel_norm, playlists_norm, desc_norm FROM search_docs WHERE video_id = ?", (video_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()

def get_unindexed_search_video_ids() -> List[str]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM videos WHERE id NOT IN (SELECT video_id FROM search_docs)")
        return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()

def get_unembedded_search_video_ids(limit: int = 100) -> List[str]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT video_id FROM search_docs WHERE embedding IS NULL LIMIT ?", (limit,))
        return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()

def update_search_doc_embedding(video_id: str, embedding_bytes: bytes) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("UPDATE search_docs SET embedding = ? WHERE video_id = ?", (embedding_bytes, video_id))
            return cur.rowcount > 0
    finally:
        conn.close()

def get_all_search_embeddings() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT video_id, embedding FROM search_docs WHERE embedding IS NOT NULL")
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def get_search_docs_data(video_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        if video_ids is not None:
            if not video_ids:
                return []
            placeholders = ",".join("?" for _ in video_ids)
            sql = f"""
                SELECT 
                    sd.video_id,
                    sd.title_norm,
                    sd.channel_norm,
                    sd.playlists_norm,
                    sd.desc_norm,
                    v.title AS raw_title,
                    v.channel_title AS raw_channel,
                    v.thumbnail,
                    v.published_at,
                    v.duration_seconds,
                    v.embeddable,
                    v.live_status,
                    v.is_short,
                    COALESCE(ws.watched, 0) AS watched,
                    COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                    CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
                FROM search_docs sd
                JOIN videos v ON sd.video_id = v.id
                LEFT JOIN watch_state ws ON v.id = ws.video_id
                LEFT JOIN watch_later wl ON v.id = wl.video_id
                WHERE sd.video_id IN ({placeholders})
            """
            cur.execute(sql, video_ids)
        else:
            sql = """
                SELECT 
                    sd.video_id,
                    sd.title_norm,
                    sd.channel_norm,
                    sd.playlists_norm,
                    sd.desc_norm,
                    v.title AS raw_title,
                    v.channel_title AS raw_channel,
                    v.thumbnail,
                    v.published_at,
                    v.duration_seconds,
                    v.embeddable,
                    v.live_status,
                    v.is_short,
                    COALESCE(ws.watched, 0) AS watched,
                    COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                    CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
                FROM search_docs sd
                JOIN videos v ON sd.video_id = v.id
                LEFT JOIN watch_state ws ON v.id = ws.video_id
                LEFT JOIN watch_later wl ON v.id = wl.video_id
            """
            cur.execute(sql)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def get_candidate_video_ids_fts(tokens: List[str], limit: int = 500) -> List[str]:
    """Finds candidate video IDs using FTS5 with prefix queries or LIKE fallback."""
    if not tokens:
        return []
    clean_tokens = [re.sub(r'[^a-zA-Z0-9]', '', t) for t in tokens if len(t.strip()) > 0]
    clean_tokens = [t for t in clean_tokens if t]
    if not clean_tokens:
        return []

    conn = get_db()
    try:
        cur = conn.cursor()
        # 1. Try search_docs_fts OR videos_fts with OR / prefix matching
        try:
            fts_query = " OR ".join(f'"{t}"*' for t in clean_tokens)
            cur.execute("""
                SELECT video_id FROM search_docs_fts WHERE search_docs_fts MATCH ? LIMIT ?
            """, (fts_query, limit))
            results = [r[0] for r in cur.fetchall()]
            if results:
                return results
        except sqlite3.OperationalError:
            pass

        # 2. LIKE fallback across search_docs
        like_clauses = []
        params = []
        for t in clean_tokens[:8]:
            like_clauses.append("(title_norm LIKE ? OR channel_norm LIKE ? OR playlists_norm LIKE ? OR desc_norm LIKE ?)")
            param = f"%{t}%"
            params.extend([param, param, param, param])

        sql = f"SELECT video_id FROM search_docs WHERE {' OR '.join(like_clauses)} LIMIT ?"
        params.append(limit)
        cur.execute(sql, params)
        return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()

def get_video_raw_search_fields(video_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, channel_id, channel_title, title, description FROM videos WHERE id = ?", (video_id,))
        v_row = cur.fetchone()
        if not v_row:
            return None
        v = dict(v_row)

        # Get channel name if missing
        if not v.get("channel_title") and v.get("channel_id"):
            cur.execute("SELECT title FROM channels WHERE id = ?", (v["channel_id"],))
            ch_row = cur.fetchone()
            if ch_row:
                v["channel_title"] = ch_row[0]

        # Get playlists
        cur.execute("""
            SELECT p.title FROM playlists p
            JOIN playlist_videos pv ON p.id = pv.playlist_id
            WHERE pv.video_id = ?
        """, (video_id,))
        pl_rows = cur.fetchall()
        v["playlists"] = [r[0] for r in pl_rows]
        return v
    finally:
        conn.close()

def get_all_videos_raw_search_fields(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        sql = """
            SELECT 
                v.id,
                v.channel_id,
                COALESCE(v.channel_title, c.title, '') AS channel_title,
                v.title,
                COALESCE(v.description, '') AS description,
                COALESCE(GROUP_CONCAT(p.title, ' | '), '') AS playlists_joined
            FROM videos v
            LEFT JOIN channels c ON v.channel_id = c.id
            LEFT JOIN playlist_videos pv ON v.id = pv.video_id
            LEFT JOIN playlists p ON pv.playlist_id = p.id
            GROUP BY v.id
        """
        if limit:
            sql += f" LIMIT {int(limit)}"
        cur.execute(sql)
        items = []
        for r in cur.fetchall():
            d = dict(r)
            pl_str = d.pop("playlists_joined", "")
            d["playlists"] = [p.strip() for p in pl_str.split("|") if p.strip()] if pl_str else []
            items.append(d)
        return items
    finally:
        conn.close()

def get_search_indexing_status() -> Dict[str, Any]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM videos")
        total_videos = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM search_docs")
        indexed_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM search_docs WHERE embedding IS NOT NULL")
        embedded_count = cur.fetchone()[0]

        return {
            "total_videos": total_videos,
            "indexed_docs": indexed_count,
            "embedded_docs": embedded_count,
            "indexing_complete": (indexed_count >= total_videos and total_videos > 0)
        }
    finally:
        conn.close()

# Synonyms
def get_synonyms() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, term, alias FROM synonyms ORDER BY term ASC, alias ASC")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def add_synonym(term: str, alias: str) -> Dict[str, Any]:
    t = term.strip().lower()
    a = alias.strip().lower()
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("""
                INSERT INTO synonyms (term, alias) VALUES (?, ?)
                ON CONFLICT(term, alias) DO NOTHING
            """, (t, a))
            last_id = cur.lastrowid
            if not last_id:
                cur = conn.execute("SELECT id FROM synonyms WHERE term = ? AND alias = ?", (t, a))
                row = cur.fetchone()
                last_id = row[0] if row else 0
        return {"id": last_id, "term": t, "alias": a}
    finally:
        conn.close()

def delete_synonym(synonym_id: int) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM synonyms WHERE id = ?", (synonym_id,))
            return cur.rowcount > 0
    finally:
        conn.close()

def get_synonyms_map() -> Dict[str, List[str]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT term, alias FROM synonyms")
        mapping: Dict[str, List[str]] = {}
        for r in cur.fetchall():
            t = r[0].strip().lower()
            a = r[1].strip().lower()
            mapping.setdefault(t, []).append(a)
            # Bidirectional synonym matching
            mapping.setdefault(a, []).append(t)
        return mapping
    finally:
        conn.close()

# Saved Searches
def get_saved_searches() -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, name, query, filters, created_at FROM saved_searches ORDER BY created_at DESC")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

def add_saved_search(name: str, query: str, filters: Optional[str] = None) -> Dict[str, Any]:
    search_id = f"ss_{int(time.time() * 1000)}"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    try:
        with conn:
            conn.execute("""
                INSERT INTO saved_searches (id, name, query, filters, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (search_id, name.strip(), query.strip(), filters or "", now))
        return {"id": search_id, "name": name.strip(), "query": query.strip(), "filters": filters or "", "created_at": now}
    finally:
        conn.close()

def delete_saved_search(search_id: str) -> bool:
    conn = get_db()
    try:
        with conn:
            cur = conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,))
            return cur.rowcount > 0
    finally:
        conn.close()
