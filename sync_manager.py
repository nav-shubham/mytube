import threading
import time
import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any

from database import (
    get_channels,
    get_channel,
    get_channel_existing_video_ids,
    upsert_videos,
    update_channel,
    get_playlists,
    get_playlist,
    get_playlist_existing_video_ids,
    update_playlist,
    sync_playlist_videos
)
from youtube import (
    YouTubeClient,
    YouTubeQuotaExceededError,
    YouTubeInvalidKeyError,
    YouTubeAPIError
)

logger = logging.getLogger("mytube.sync")


class SyncManager:
    def __init__(self, youtube_client: YouTubeClient, refresh_minutes: int = 60, shorts_max_seconds: int = 60, on_videos_synced: Optional[Any] = None):
        self.youtube = youtube_client
        self.refresh_minutes = max(1, refresh_minutes)
        self.shorts_max_seconds = shorts_max_seconds
        self.on_videos_synced = on_videos_synced
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        # State tracking
        self.is_syncing = False
        self.last_synced_at: Optional[str] = None
        self.last_error: Optional[str] = None
        self.quota_exceeded: bool = False
        self.current_item: str = ""
        self.progress_message: str = "Idle"
        self.synced_videos_count: int = 0
        self._loop_count: int = 0

    def get_status(self) -> Dict[str, Any]:
        return {
            "is_syncing": self.is_syncing,
            "last_synced_at": self.last_synced_at,
            "last_error": self.last_error,
            "quota_exceeded": self.quota_exceeded,
            "current_item": self.current_item,
            "progress_message": self.progress_message,
            "has_api_key": self.youtube.has_api_key(),
            "refresh_minutes": self.refresh_minutes
        }

    def start_background_loop(self):
        """Starts the periodic background sync thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="MyTubeSyncWorker", daemon=True)
        self._thread.start()
        logger.info("Background sync thread started. Refresh interval: %s minutes", self.refresh_minutes)

    def stop_background_loop(self):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def trigger_sync(self, channel_id: Optional[str] = None, playlist_id: Optional[str] = None, full_history: bool = False) -> bool:
        """Triggers an immediate sync of all items, a single channel, or a single playlist."""
        if self.is_syncing:
            logger.info("Sync already in progress; trigger ignored.")
            return False

        def _worker():
            if playlist_id:
                self.sync_playlist(playlist_id, full_sync=full_history)
            elif channel_id:
                self.sync_channel(channel_id, full_history=full_history)
            else:
                self.sync_all(full_playlist_check=full_history)

        t = threading.Thread(target=_worker, name="MyTubeManualSync", daemon=True)
        t.start()
        return True

    def _run_loop(self):
        # Initial sync on startup (short grace period for server to bind)
        time.sleep(3)
        if not self._stop_event.is_set():
            logger.info("Running initial channels and playlists sync...")
            self.sync_all(full_playlist_check=False)

        while not self._stop_event.is_set():
            interval_sec = self.refresh_minutes * 60
            self._wake_event.wait(timeout=interval_sec)
            self._wake_event.clear()

            if self._stop_event.is_set():
                break

            self._loop_count += 1
            # Re-check full playlist once every 24 cycles (e.g. once a day if hourly)
            full_playlist_check = (self._loop_count % max(1, int(1440 / self.refresh_minutes))) == 0

            logger.info("Running scheduled sync (full_playlist_check=%s)...", full_playlist_check)
            self.sync_all(full_playlist_check=full_playlist_check)

    def sync_channel(self, channel_id: str, full_history: bool = False) -> bool:
        """Syncs a single channel. Thread-safe."""
        if not self.youtube.has_api_key():
            self.last_error = "YouTube API key is missing. Please configure it in .env."
            return False

        with self._lock:
            self.is_syncing = True
            ch = get_channel(channel_id)
            if not ch:
                self.is_syncing = False
                return False

            self.current_item = ch["title"]
            self.progress_message = f"Syncing channel {ch['title']}..."
            logger.info("Starting sync for channel: %s (%s)", ch["title"], channel_id)

            try:
                existing_ids = set() if full_history else get_channel_existing_video_ids(channel_id)
                # If existing videos exist, stop as soon as we hit one (max_videos=None).
                # If brand new channel without videos, fetch initial page of 50 and let backfill pull history.
                max_vids = None if existing_ids else 50

                videos = self.youtube.fetch_channel_videos(
                    channel_id=channel_id,
                    uploads_playlist_id=ch["uploads_playlist_id"],
                    existing_video_ids=existing_ids,
                    max_videos=max_vids,
                    shorts_max_seconds=self.shorts_max_seconds
                )

                if videos:
                    upsert_videos(videos)
                    self.synced_videos_count += len(videos)
                    if self.on_videos_synced:
                        try:
                            self.on_videos_synced(videos)
                        except Exception:
                            pass

                now_iso = datetime.now(timezone.utc).isoformat()
                update_channel(channel_id, last_synced_at=now_iso)
                self.last_synced_at = now_iso
                self.quota_exceeded = False
                self.last_error = None
                self.progress_message = f"Synced {len(videos)} videos from {ch['title']}"
                logger.info("Successfully synced %d videos for channel %s", len(videos), ch["title"])
                return True

            except YouTubeQuotaExceededError as e:
                self.quota_exceeded = True
                self.last_error = str(e)
                self.progress_message = "Quota exceeded"
                logger.error("Quota exceeded during sync for channel %s: %s", channel_id, e)
                return False
            except YouTubeInvalidKeyError as e:
                self.last_error = str(e)
                self.progress_message = "Invalid API Key"
                logger.error("Invalid API key error: %s", e)
                return False
            except Exception as e:
                self.last_error = f"Error syncing {ch['title']}: {e}"
                self.progress_message = f"Failed to sync {ch['title']}"
                logger.exception("Error syncing channel %s: %s", channel_id, e)
                return False
            finally:
                self.is_syncing = False
                self.current_item = ""

    def sync_playlist(self, playlist_id: str, full_sync: bool = False) -> bool:
        """Syncs a single playlist. Thread-safe."""
        if not self.youtube.has_api_key():
            self.last_error = "YouTube API key is missing. Please configure it in .env."
            return False

        with self._lock:
            self.is_syncing = True
            pl = get_playlist(playlist_id)
            if not pl:
                self.is_syncing = False
                return False

            self.current_item = pl["title"]
            self.progress_message = f"Syncing playlist {pl['title']}..."
            logger.info("Starting sync for playlist: %s (%s)", pl["title"], playlist_id)

            try:
                existing_ids = set() if full_sync else get_playlist_existing_video_ids(playlist_id)
                videos = self.youtube.fetch_playlist_videos(
                    playlist_id=playlist_id,
                    existing_video_ids=existing_ids,
                    full_sync=full_sync,
                    shorts_max_seconds=self.shorts_max_seconds
                )

                if videos:
                    sync_playlist_videos(playlist_id, videos, full_sync=full_sync)
                    self.synced_videos_count += len(videos)

                now_iso = datetime.now(timezone.utc).isoformat()
                update_playlist(playlist_id, last_synced_at=now_iso)
                self.last_synced_at = now_iso
                self.quota_exceeded = False
                self.last_error = None
                self.progress_message = f"Synced {len(videos)} videos from playlist {pl['title']}"
                logger.info("Successfully synced %d videos for playlist %s", len(videos), pl["title"])
                return True

            except YouTubeQuotaExceededError as e:
                self.quota_exceeded = True
                self.last_error = str(e)
                self.progress_message = "Quota exceeded"
                logger.error("Quota exceeded during sync for playlist %s: %s", playlist_id, e)
                return False
            except YouTubeInvalidKeyError as e:
                self.last_error = str(e)
                self.progress_message = "Invalid API Key"
                logger.error("Invalid API key error: %s", e)
                return False
            except Exception as e:
                self.last_error = f"Error syncing playlist {pl['title']}: {e}"
                self.progress_message = f"Failed to sync playlist {pl['title']}"
                logger.exception("Error syncing playlist %s: %s", playlist_id, e)
                return False
            finally:
                self.is_syncing = False
                self.current_item = ""

    def sync_all(self, full_playlist_check: bool = False):
        """Syncs all channels and all playlists sequentially."""
        if not self.youtube.has_api_key():
            self.last_error = "YouTube API key is missing. Add YOUTUBE_API_KEY to your .env file."
            logger.warning("Cannot sync: YouTube API key not configured.")
            return

        with self._lock:
            self.is_syncing = True
            channels = get_channels()
            playlists = get_playlists()
            total_items = len(channels) + len(playlists)

            if total_items == 0:
                self.is_syncing = False
                self.progress_message = "Nothing to sync"
                return

            logger.info("Starting sync for %d channels and %d playlists...", len(channels), len(playlists))
            self.synced_videos_count = 0
            self.last_error = None
            step = 0

            # 1. Channels
            for ch in channels:
                step += 1
                channel_id = ch["id"]
                title = ch["title"]
                self.current_item = title
                self.progress_message = f"[{step}/{total_items}] Channel: {title}..."

                try:
                    existing_ids = get_channel_existing_video_ids(channel_id)
                    max_vids = None if existing_ids else 50

                    videos = self.youtube.fetch_channel_videos(
                        channel_id=channel_id,
                        uploads_playlist_id=ch["uploads_playlist_id"],
                        existing_video_ids=existing_ids,
                        max_videos=max_vids,
                        shorts_max_seconds=self.shorts_max_seconds
                    )

                    if videos:
                        upsert_videos(videos)
                        self.synced_videos_count += len(videos)
                        if self.on_videos_synced:
                            try:
                                self.on_videos_synced(videos)
                            except Exception:
                                pass

                    now_iso = datetime.now(timezone.utc).isoformat()
                    update_channel(channel_id, last_synced_at=now_iso)
                except YouTubeQuotaExceededError as e:
                    self.quota_exceeded = True
                    self.last_error = str(e)
                    self.progress_message = "Quota exceeded"
                    logger.error("Quota exceeded while syncing %s. Halting sync cycle.", title)
                    break
                except YouTubeInvalidKeyError as e:
                    self.last_error = str(e)
                    self.progress_message = "Invalid API Key"
                    logger.error("Invalid API key error: %s. Halting sync cycle.", e)
                    break
                except Exception as e:
                    logger.warning("Failed to sync channel %s: %s. Continuing...", title, e)

            if self.quota_exceeded:
                self.is_syncing = False
                self.current_item = ""
                return

            # 2. Playlists
            for pl in playlists:
                step += 1
                pl_id = pl["id"]
                title = pl["title"]
                self.current_item = title
                self.progress_message = f"[{step}/{total_items}] Playlist: {title}..."

                try:
                    existing_ids = set() if full_playlist_check else get_playlist_existing_video_ids(pl_id)
                    videos = self.youtube.fetch_playlist_videos(
                        playlist_id=pl_id,
                        existing_video_ids=existing_ids,
                        full_sync=full_playlist_check,
                        shorts_max_seconds=self.shorts_max_seconds
                    )

                    if videos:
                        sync_playlist_videos(pl_id, videos, full_sync=full_playlist_check)
                        self.synced_videos_count += len(videos)

                    now_iso = datetime.now(timezone.utc).isoformat()
                    update_playlist(pl_id, last_synced_at=now_iso)
                except YouTubeQuotaExceededError as e:
                    self.quota_exceeded = True
                    self.last_error = str(e)
                    self.progress_message = "Quota exceeded"
                    logger.error("Quota exceeded while syncing playlist %s. Halting sync cycle.", title)
                    break
                except YouTubeInvalidKeyError as e:
                    self.last_error = str(e)
                    self.progress_message = "Invalid API Key"
                    break
                except Exception as e:
                    logger.warning("Failed to sync playlist %s: %s. Continuing...", title, e)

            now_iso = datetime.now(timezone.utc).isoformat()
            self.last_synced_at = now_iso
            self.is_syncing = False
            self.current_item = ""
            self.progress_message = f"Sync complete. {self.synced_videos_count} videos processed."
            logger.info("Sync finished. Total videos processed: %d", self.synced_videos_count)
