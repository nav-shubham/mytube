import sqlite3
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Set

DB_FILE = os.environ.get("DB_FILE", "mytube.db")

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
                max_videos INTEGER DEFAULT 200
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY,
                channel_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                thumbnail TEXT,
                published_at TEXT NOT NULL,
                duration_seconds INTEGER DEFAULT 0,
                embeddable INTEGER DEFAULT 1,
                live_status TEXT DEFAULT 'none',
                is_short INTEGER DEFAULT 0,
                FOREIGN KEY (channel_id) REFERENCES channels (id) ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS watch_state (
                video_id TEXT PRIMARY KEY,
                watched INTEGER DEFAULT 0,
                progress_seconds INTEGER DEFAULT 0,
                updated_at TEXT,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS watch_later (
                video_id TEXT PRIMARY KEY,
                added_at TEXT NOT NULL,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_channel_published ON videos(channel_id, published_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_published ON videos(published_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_is_short ON videos(is_short)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_watch_state_watched ON watch_state(watched)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_watch_later_added ON watch_later(added_at DESC)")

        # Set up FTS5 for video title search if available
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS videos_fts USING fts5(id UNINDEXED, title, content='videos', content_rowid='rowid')")
            
            # Triggers to keep FTS in sync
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
            # FTS5 not supported in this SQLite build; LIKE fallback will be used
            pass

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
                INSERT INTO channels (id, title, handle, thumbnail, uploads_playlist_id, group_name, added_at, max_videos)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    handle=excluded.handle,
                    thumbnail=excluded.thumbnail,
                    uploads_playlist_id=excluded.uploads_playlist_id,
                    group_name=COALESCE(channels.group_name, excluded.group_name),
                    max_videos=excluded.max_videos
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
            return cur.rowcount > 0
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
                    INSERT INTO videos (id, channel_id, title, description, thumbnail, published_at, duration_seconds, embeddable, live_status, is_short)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        title=excluded.title,
                        description=excluded.description,
                        thumbnail=excluded.thumbnail,
                        published_at=excluded.published_at,
                        duration_seconds=excluded.duration_seconds,
                        embeddable=excluded.embeddable,
                        live_status=excluded.live_status,
                        is_short=excluded.is_short
                """, (
                    v["id"], v["channel_id"], v["title"], v.get("description", ""),
                    v.get("thumbnail", ""), v["published_at"], v.get("duration_seconds", 0),
                    v.get("embeddable", 1), v.get("live_status", "none"), v.get("is_short", 0)
                ))
                inserted_count += cur.rowcount
        return inserted_count
    finally:
        conn.close()

def get_videos(channel_id: Optional[str] = None,
               group_name: Optional[str] = None,
               unwatched_only: bool = False,
               include_shorts: bool = False,
               date_range: Optional[str] = None,
               search_query: Optional[str] = None,
               watch_later_only: bool = False,
               page: int = 1,
               limit: int = 30) -> Dict[str, Any]:
    conn = get_db()
    try:
        conditions = ["1=1"]
        params: List[Any] = []

        if channel_id:
            conditions.append("v.channel_id = ?")
            params.append(channel_id)

        if group_name:
            conditions.append("c.group_name = ?")
            params.append(group_name)

        if not include_shorts:
            conditions.append("v.is_short = 0")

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
                    # Check if videos_fts table exists
                    fts_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='videos_fts'").fetchone()
                    if fts_check:
                        # Sanitize tokens and perform prefix AND match in FTS5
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

        # Count total
        count_query = f"""
            SELECT COUNT(*) 
            FROM videos v
            JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            WHERE {where_clause}
        """
        total = conn.execute(count_query, params).fetchone()[0]

        # Select videos
        select_query = f"""
            SELECT 
                v.*,
                c.title AS channel_title,
                c.handle AS channel_handle,
                c.thumbnail AS channel_thumbnail,
                c.group_name AS channel_group,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
            WHERE {where_clause}
            ORDER BY { 'wl.added_at DESC' if watch_later_only else 'v.published_at DESC' }
            LIMIT ? OFFSET ?
        """
        cur = conn.execute(select_query, params + [limit, offset])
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
                c.title AS channel_title,
                c.handle AS channel_handle,
                c.thumbnail AS channel_thumbnail,
                c.group_name AS channel_group,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            JOIN channels c ON v.channel_id = c.id
            LEFT JOIN watch_state ws ON v.id = ws.video_id
            LEFT JOIN watch_later wl ON v.id = wl.video_id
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
                c.title AS channel_title,
                c.handle AS channel_handle,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            JOIN channels c ON v.channel_id = c.id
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
                c.title AS channel_title,
                c.handle AS channel_handle,
                COALESCE(ws.watched, 0) AS watched,
                COALESCE(ws.progress_seconds, 0) AS progress_seconds,
                CASE WHEN wl.video_id IS NOT NULL THEN 1 ELSE 0 END AS in_watch_later
            FROM videos v
            JOIN channels c ON v.channel_id = c.id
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
            # Check existing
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
