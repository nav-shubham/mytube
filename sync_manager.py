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
    update_channel
)
from youtube import (
    YouTubeClient,
    YouTubeQuotaExceededError,
    YouTubeInvalidKeyError,
    YouTubeAPIError
)

logger = logging.getLogger("mytube.sync")


class SyncManager:
    def __init__(self, youtube_client: YouTubeClient, refresh_minutes: int = 60, shorts_max_seconds: int = 60):
        self.youtube = youtube_client
        self.refresh_minutes = max(1, refresh_minutes)
        self.shorts_max_seconds = shorts_max_seconds
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        # State tracking
        self.is_syncing = False
        self.last_synced_at: Optional[str] = None
        self.last_error: Optional[str] = None
        self.quota_exceeded: bool = False
        self.current_channel: str = ""
        self.progress_message: str = "Idle"
        self.synced_videos_count: int = 0

    def get_status(self) -> Dict[str, Any]:
        return {
            "is_syncing": self.is_syncing,
            "last_synced_at": self.last_synced_at,
            "last_error": self.last_error,
            "quota_exceeded": self.quota_exceeded,
            "current_channel": self.current_channel,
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

    def trigger_sync(self, channel_id: Optional[str] = None, full_history: bool = False) -> bool:
        """Triggers an immediate sync either of all channels or a single channel."""
        if self.is_syncing:
            logger.info("Sync already in progress; trigger ignored.")
            return False

        def _worker():
            if channel_id:
                self.sync_channel(channel_id, full_history=full_history)
            else:
                self.sync_all_channels()

        t = threading.Thread(target=_worker, name="MyTubeManualSync", daemon=True)
        t.start()
        return True

    def _run_loop(self):
        # Initial sync on startup (after a short 3s grace period for server to bind)
        time.sleep(3)
        if not self._stop_event.is_set():
            logger.info("Running initial channel sync...")
            self.sync_all_channels()

        while not self._stop_event.is_set():
            # Wait for either refresh timeout or manual wake
            interval_sec = self.refresh_minutes * 60
            self._wake_event.wait(timeout=interval_sec)
            self._wake_event.clear()

            if self._stop_event.is_set():
                break

            logger.info("Running scheduled channel sync...")
            self.sync_all_channels()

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

            self.current_channel = ch["title"]
            self.progress_message = f"Syncing {ch['title']}..."
            logger.info("Starting sync for channel: %s (%s)", ch["title"], channel_id)

            try:
                existing_ids = set() if full_history else get_channel_existing_video_ids(channel_id)
                max_vids = None if full_history else ch.get("max_videos", 200)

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
                self.current_channel = ""

    def sync_all_channels(self):
        """Syncs all added channels sequentially. Failure of one channel doesn't stop others."""
        if not self.youtube.has_api_key():
            self.last_error = "YouTube API key is missing. Add YOUTUBE_API_KEY to your .env file."
            logger.warning("Cannot sync channels: YouTube API key not configured.")
            return

        with self._lock:
            self.is_syncing = True
            channels = get_channels()
            total = len(channels)
            if total == 0:
                self.is_syncing = False
                self.progress_message = "No channels to sync"
                return

            logger.info("Starting sync for all %d channels...", total)
            self.synced_videos_count = 0
            self.last_error = None

            for i, ch in enumerate(channels, start=1):
                channel_id = ch["id"]
                title = ch["title"]
                self.current_channel = title
                self.progress_message = f"[{i}/{total}] Syncing {title}..."

                try:
                    existing_ids = get_channel_existing_video_ids(channel_id)
                    max_vids = ch.get("max_videos", 200)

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

                    now_iso = datetime.now(timezone.utc).isoformat()
                    update_channel(channel_id, last_synced_at=now_iso)
                    logger.info("[%d/%d] Synced %d new/updated videos for %s", i, total, len(videos), title)

                except YouTubeQuotaExceededError as e:
                    self.quota_exceeded = True
                    self.last_error = str(e)
                    self.progress_message = "Quota exceeded"
                    logger.error("Quota exceeded while syncing %s. Halting sync cycle.", title)
                    break # Stop sync loop on quota exceeded
                except YouTubeInvalidKeyError as e:
                    self.last_error = str(e)
                    self.progress_message = "Invalid API Key"
                    logger.error("Invalid API key error: %s. Halting sync cycle.", e)
                    break
                except Exception as e:
                    logger.warning("Failed to sync channel %s (%s): %s. Continuing with other channels.", title, channel_id, e)
                    # Do not stop other channels! Continue loop.

            now_iso = datetime.now(timezone.utc).isoformat()
            self.last_synced_at = now_iso
            self.is_syncing = False
            self.current_channel = ""
            self.progress_message = f"Sync complete. {self.synced_videos_count} videos processed."
            logger.info("Sync finished. Total videos processed in this cycle: %d", self.synced_videos_count)
