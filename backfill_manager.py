import threading
import time
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List, Tuple

from database import (
    get_pending_backfill_targets,
    update_backfill_progress,
    reset_target_backfill,
    get_backfill_summary,
    get_today_quota_usage,
    get_pt_date_str,
    PT_TZ,
    upsert_videos,
    sync_playlist_videos,
    get_channel,
    get_playlist
)
from youtube import (
    YouTubeClient,
    YouTubeQuotaExceededError,
    YouTubeInvalidKeyError,
    YouTubeAPIError
)

logger = logging.getLogger("mytube.backfill")


def seconds_until_pt_midnight() -> int:
    """Calculates seconds remaining until midnight in Pacific Time (YouTube API quota reset)."""
    now_pt = datetime.now(PT_TZ)
    next_midnight = (now_pt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    delta = (next_midnight - now_pt).total_seconds()
    return max(60, int(delta))


class BackfillManager:
    """
    Manages throttled, quota-safe background backfill of full video histories
    for all added channels and playlists.
    """

    def __init__(
        self,
        youtube_client: YouTubeClient,
        enabled: bool = True,
        pages_per_batch: int = 4,
        delay_seconds: int = 5,
        batch_pause_seconds: int = 60,
        daily_quota: int = 6000,
        shorts_max_seconds: int = 60,
        on_batch_complete: Optional[Any] = None
    ):
        self.youtube = youtube_client
        self.enabled = enabled
        self.pages_per_batch = max(1, pages_per_batch)
        self.delay_seconds = max(0, delay_seconds)
        self.batch_pause_seconds = max(0, batch_pause_seconds)
        self.daily_quota = max(100, daily_quota)
        self.shorts_max_seconds = shorts_max_seconds
        self.on_batch_complete = on_batch_complete

        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        # Operational state
        self.is_running: bool = False
        self.is_paused: bool = False
        self.quota_exceeded: bool = False
        self.last_quota_check_date: str = get_pt_date_str()
        self.current_item: str = ""
        self.progress_message: str = "Idle"
        self.next_batch_timestamp: float = 0.0
        self._priority_queue: List[Tuple[str, str]] = []

    def start(self):
        """Starts the background backfill worker thread."""
        if not self.enabled:
            logger.info("Backfill is disabled by configuration (BACKFILL_ENABLED=false).")
            return
        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="MyTubeBackfillWorker", daemon=True)
        self._thread.start()
        logger.info(
            "Backfill manager started: %d pages/batch, %ds call delay, %ds batch pause, daily quota limit: %d",
            self.pages_per_batch, self.delay_seconds, self.batch_pause_seconds, self.daily_quota
        )

    def stop(self):
        """Stops the background worker thread."""
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self.is_running = False

    def pause(self):
        """Pauses backfill."""
        with self._lock:
            self.is_paused = True
            self.progress_message = "Backfill paused by user"
        logger.info("Backfill paused by user.")

    def resume(self):
        """Resumes backfill."""
        with self._lock:
            self.is_paused = False
            self.progress_message = "Resuming backfill..."
        self._wake_event.set()
        logger.info("Backfill resumed by user.")

    def prioritize(self, target_type: str, target_id: str):
        """Moves a target to the front of the backfill queue and wakes the worker."""
        with self._lock:
            self._priority_queue = [item for item in self._priority_queue if item != (target_type, target_id)]
            self._priority_queue.insert(0, (target_type, target_id))
            reset_target_backfill(target_type, target_id)
        self._wake_event.set()
        logger.info("Prioritized %s %s for backfill.", target_type, target_id)

    def get_status(self) -> Dict[str, Any]:
        """Returns comprehensive status for UI display and polling."""
        now = time.time()
        next_in = max(0, int(self.next_batch_timestamp - now)) if self.next_batch_timestamp > now else 0
        summary = get_backfill_summary()
        today_usage = get_today_quota_usage()

        display_status = "idle"
        if not self.enabled:
            display_status = "disabled"
        elif self.is_paused:
            display_status = "paused"
        elif self.quota_exceeded or today_usage >= self.daily_quota:
            display_status = "paused_quota"
        elif self.is_running:
            display_status = "running"
        elif summary.get("done_items", 0) == summary.get("total_items", 0) and summary.get("total_items", 0) > 0:
            display_status = "all_done"

        return {
            "enabled": self.enabled,
            "status": display_status,
            "is_running": self.is_running,
            "is_paused": self.is_paused,
            "quota_exceeded": self.quota_exceeded,
            "quota_used_today": today_usage,
            "quota_limit": self.daily_quota,
            "current_item": self.current_item,
            "progress_message": self.progress_message,
            "seconds_to_next_batch": next_in,
            "summary": summary
        }

    def _sleep_interruptible(self, seconds: float) -> bool:
        """
        Sleeps for the given duration, breaking early if stopped or awakened.
        Returns True if completed naturally, False if stopped or awakened early.
        """
        if seconds <= 0:
            return True
        end_time = time.time() + seconds
        while time.time() < end_time:
            if self._stop_event.is_set():
                return False
            if self._wake_event.is_set():
                self._wake_event.clear()
                return False
            sleep_chunk = min(0.5, max(0.0, end_time - time.time()))
            if sleep_chunk > 0:
                time.sleep(sleep_chunk)
        return True

    def _get_next_target(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            while self._priority_queue:
                pt_type, pt_id = self._priority_queue.pop(0)
                if pt_type == "channel":
                    ch = get_channel(pt_id)
                    if ch and ch.get("uploads_playlist_id"):
                        return {
                            "type": "channel",
                            "id": ch["id"],
                            "title": ch["title"],
                            "playlist_id": ch["uploads_playlist_id"],
                            "group_name": ch.get("group_name", "General"),
                            "backfill_status": ch.get("backfill_status", "pending"),
                            "backfill_next_page_token": ch.get("backfill_next_page_token"),
                            "backfill_fetched_count": ch.get("backfill_fetched_count", 0),
                            "backfill_total_count": ch.get("backfill_total_count", 0),
                            "backfill_last_run_at": ch.get("backfill_last_run_at")
                        }
                elif pt_type == "playlist":
                    pl = get_playlist(pt_id)
                    if pl:
                        return {
                            "type": "playlist",
                            "id": pl["id"],
                            "title": pl["title"],
                            "playlist_id": pl["id"],
                            "group_name": pl.get("group_name", "Playlists"),
                            "backfill_status": pl.get("backfill_status", "pending"),
                            "backfill_next_page_token": pl.get("backfill_next_page_token"),
                            "backfill_fetched_count": pl.get("backfill_fetched_count", 0),
                            "backfill_total_count": pl.get("backfill_total_count", 0),
                            "backfill_last_run_at": pl.get("backfill_last_run_at")
                        }

        # Otherwise pick the next target from DB (round-robin sorted by last_run_at)
        targets = get_pending_backfill_targets()
        if targets:
            return targets[0]
        return None

    def _run_loop(self):
        # Initial brief sleep on startup
        time.sleep(3)

        while not self._stop_event.is_set():
            if not self.youtube.has_api_key():
                self.progress_message = "YouTube API key not configured"
                self._sleep_interruptible(60)
                continue

            if self.is_paused:
                self.is_running = False
                self._sleep_interruptible(10)
                continue

            # Reset quota flag if new Pacific Time day has started
            current_pt_date = get_pt_date_str()
            if current_pt_date != self.last_quota_check_date:
                self.last_quota_check_date = current_pt_date
                self.quota_exceeded = False

            today_quota = get_today_quota_usage()
            if self.quota_exceeded or today_quota >= self.daily_quota:
                sleep_secs = seconds_until_pt_midnight()
                self.progress_message = f"Quota pause (used {today_quota}/{self.daily_quota} units). Resumes at midnight PT."
                self.is_running = False
                logger.info("Backfill paused until Pacific midnight (%ds remaining).", sleep_secs)
                self._sleep_interruptible(sleep_secs)
                self.quota_exceeded = False
                continue

            target = self._get_next_target()
            if not target:
                self.is_running = False
                self.current_item = ""
                self.progress_message = "All channels and playlists complete."
                self._sleep_interruptible(30)
                continue

            # Run a batch for this target
            self._process_batch(target)

    def _process_batch(self, target: Dict[str, Any]):
        target_type = target["type"]
        target_id = target["id"]
        target_title = target["title"]
        playlist_id = target["playlist_id"]

        self.is_running = True
        self.current_item = target_title
        self.progress_message = f"Backfilling {target_title}..."
        update_backfill_progress(target_type, target_id, status="running")

        next_token = target.get("backfill_next_page_token")
        batch_error = False
        reached_end = False

        for page_idx in range(self.pages_per_batch):
            if self._stop_event.is_set() or self.is_paused:
                update_backfill_progress(target_type, target_id, status="pending", next_page_token=next_token)
                self.is_running = False
                return

            # Check daily quota budget before call
            if get_today_quota_usage() >= self.daily_quota:
                self.progress_message = f"Daily backfill quota reached ({self.daily_quota}). Pausing until tomorrow."
                update_backfill_progress(target_type, target_id, status="pending", next_page_token=next_token)
                break

            try:
                page_data = self.youtube.fetch_playlist_page(
                    playlist_id=playlist_id,
                    page_token=next_token,
                    shorts_max_seconds=self.shorts_max_seconds
                )
            except YouTubeQuotaExceededError as e:
                logger.error("Quota exceeded during backfill of %s: %s", target_title, e)
                self.quota_exceeded = True
                self.progress_message = "YouTube API quota exceeded. Paused until reset."
                update_backfill_progress(target_type, target_id, status="pending", next_page_token=next_token)
                batch_error = True
                break
            except YouTubeInvalidKeyError as e:
                logger.error("Invalid API key during backfill of %s: %s", target_title, e)
                self.progress_message = f"Invalid API key: {e}"
                update_backfill_progress(target_type, target_id, status="error")
                self.is_paused = True
                batch_error = True
                break
            except Exception as e:
                logger.warning("Error fetching backfill page for %s: %s", target_title, e)
                update_backfill_progress(target_type, target_id, status="error")
                batch_error = True
                break

            videos = page_data.get("items", [])
            next_token = page_data.get("next_page_token")
            total_count = page_data.get("total_results", 0)

            if videos:
                upsert_videos(videos)
                if target_type == "playlist":
                    sync_playlist_videos(target_id, videos, full_sync=False)

                if self.on_batch_complete:
                    try:
                        self.on_batch_complete(videos)
                    except Exception as b_err:
                        logger.debug("on_batch_complete callback error: %s", b_err)

                update_backfill_progress(
                    target_type,
                    target_id,
                    status="running",
                    next_page_token=next_token,
                    fetched_count_delta=len(videos),
                    total_count=total_count
                )
            else:
                update_backfill_progress(
                    target_type,
                    target_id,
                    status="running",
                    next_page_token=next_token,
                    fetched_count_delta=0,
                    total_count=total_count
                )

            # Check if this target reached the end
            if not next_token:
                reached_end = True
                logger.info("Backfill completed for %s (%s). Total: %d videos.", target_title, target_id, total_count)
                update_backfill_progress(
                    target_type,
                    target_id,
                    status="done",
                    next_page_token=None,
                    total_count=total_count
                )
                break

            # Delay between individual API calls in a batch
            if page_idx < self.pages_per_batch - 1:
                self.progress_message = f"Backfilling {target_title} (page {page_idx + 1}/{self.pages_per_batch})..."
                if not self._sleep_interruptible(self.delay_seconds):
                    if self._stop_event.is_set() or self.is_paused:
                        update_backfill_progress(target_type, target_id, status="pending", next_page_token=next_token)
                        self.is_running = False
                        return

        if not batch_error and not reached_end:
            # Set status back to pending so round-robin moves to the next channel/playlist
            update_backfill_progress(target_type, target_id, status="pending", next_page_token=next_token)

        # Pause between batches
        self.is_running = False
        self.next_batch_timestamp = time.time() + self.batch_pause_seconds
        self.progress_message = f"Batch finished for {target_title}. Next batch in {self.batch_pause_seconds}s."
        self._sleep_interruptible(self.batch_pause_seconds)
        self.next_batch_timestamp = 0.0
