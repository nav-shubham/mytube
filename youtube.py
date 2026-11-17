import re
import logging
from typing import Optional, Dict, Any, List, Set, Tuple
import requests

logger = logging.getLogger("mytube.youtube")

class YouTubeAPIError(Exception):
    """Base exception for YouTube API errors"""
    pass

class YouTubeQuotaExceededError(YouTubeAPIError):
    """Raised when YouTube Data API quota has been exceeded"""
    pass

class YouTubeChannelNotFoundError(YouTubeAPIError):
    """Raised when a channel could not be found"""
    pass

class YouTubeInvalidKeyError(YouTubeAPIError):
    """Raised when the provided API key is invalid"""
    pass


def parse_iso8601_duration(duration_str: str) -> int:
    """Parses ISO 8601 duration format (e.g. PT1H2M10S, PT15M, PT45S) into seconds."""
    if not duration_str or not duration_str.startswith('P'):
        return 0
    pattern = re.compile(
        r'P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?'
    )
    match = pattern.match(duration_str)
    if not match:
        return 0
    parts = match.groupdict()
    days = int(parts.get('days') or 0)
    hours = int(parts.get('hours') or 0)
    minutes = int(parts.get('minutes') or 0)
    seconds = int(parts.get('seconds') or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def parse_channel_input(raw_input: str) -> Tuple[str, str]:
    """
    Parses a user input into (type, value) where type is 'id', 'handle', or 'username'.
    Accepts:
      - https://www.youtube.com/@handle
      - youtube.com/@handle/videos
      - @handle or handle
      - https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx
      - UCxxxxxxxxxxxxxxxxxxxxxx
      - https://www.youtube.com/c/CustomName or /user/UserName
    """
    cleaned = raw_input.strip()

    # Direct UC... ID
    if re.fullmatch(r'UC[a-zA-Z0-9_-]{22}', cleaned):
        return ('id', cleaned)

    # URL with /channel/UC...
    match_channel_url = re.search(r'youtube\.com/channel/(UC[a-zA-Z0-9_-]{22})', cleaned, re.IGNORECASE)
    if match_channel_url:
        return ('id', match_channel_url.group(1))

    # URL with /@handle
    match_handle_url = re.search(r'youtube\.com/@([a-zA-Z0-9_.-]+)', cleaned, re.IGNORECASE)
    if match_handle_url:
        return ('handle', match_handle_url.group(1))

    # URL with /c/name or /user/name
    match_c_url = re.search(r'youtube\.com/(?:c|user)/([a-zA-Z0-9_.-]+)', cleaned, re.IGNORECASE)
    if match_c_url:
        return ('username', match_c_url.group(1))

    # Bare @handle
    if cleaned.startswith('@'):
        return ('handle', cleaned.lstrip('@'))

    # If it has no slashes and spaces, try handle
    if '/' not in cleaned and ' ' not in cleaned and '.' not in cleaned:
        return ('handle', cleaned)

    # Fallback to handle
    return ('handle', cleaned)


class YouTubeClient:
    BASE_URL = "https://www.googleapis.com/youtube/v3"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or ""
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "MyTube/1.0"})

    def has_api_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and self.api_key != "your_youtube_api_key_here")

    def _get(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.has_api_key():
            raise YouTubeInvalidKeyError("YouTube API key is missing or not configured in .env.")

        request_params = dict(params)
        request_params["key"] = self.api_key

        try:
            resp = self.session.get(f"{self.BASE_URL}/{endpoint}", params=request_params, timeout=15)
        except requests.RequestException as e:
            logger.error("Network error when calling YouTube API endpoint %s: %s", endpoint, e)
            raise YouTubeAPIError(f"Network error communicating with YouTube: {e}") from e

        if resp.status_code == 200:
            return resp.json()

        # Handle errors
        try:
            err_json = resp.json().get("error", {})
            errors = err_json.get("errors", [])
            reason = errors[0].get("reason", "") if errors else ""
            message = err_json.get("message", f"HTTP {resp.status_code}")
        except Exception:
            reason = ""
            message = f"HTTP {resp.status_code}: {resp.text[:200]}"

        if resp.status_code == 403 and reason in ("quotaExceeded", "rateLimitExceeded", "dailyLimitExceeded"):
            logger.error("YouTube API quota exceeded: %s", message)
            raise YouTubeQuotaExceededError("YouTube API daily quota exceeded. Cached data is still available.")
        elif resp.status_code == 400 and "keyInvalid" in reason:
            logger.error("Invalid YouTube API key: %s", message)
            raise YouTubeInvalidKeyError("YouTube API key is invalid. Please check your .env file.")
        else:
            logger.error("YouTube API request to %s failed (%s): %s", endpoint, resp.status_code, message)
            raise YouTubeAPIError(f"YouTube API error: {message}")

    def resolve_channel(self, raw_input: str) -> Dict[str, Any]:
        """
        Resolves a channel by ID, @handle, or username using channels.list.
        Does NOT use search.list (only 1 unit quota).
        """
        query_type, value = parse_channel_input(raw_input)
        params: Dict[str, Any] = {
            "part": "snippet,contentDetails"
        }

        data = None
        if query_type == "id":
            params["id"] = value
            data = self._get("channels", params)
        elif query_type == "handle":
            # YouTube API forHandle works without '@' or with '@'
            params["forHandle"] = value.lstrip("@")
            data = self._get("channels", params)
            # If not found by forHandle, try forUsername
            if not data.get("items"):
                params.pop("forHandle")
                params["forUsername"] = value.lstrip("@")
                data = self._get("channels", params)
        elif query_type == "username":
            params["forUsername"] = value
            data = self._get("channels", params)
            if not data.get("items"):
                params.pop("forUsername")
                params["forHandle"] = value
                data = self._get("channels", params)

        items = data.get("items", []) if data else []
        if not items:
            raise YouTubeChannelNotFoundError(f"Could not find YouTube channel for '{raw_input}'. Please check the handle or URL.")

        item = items[0]
        snippet = item.get("snippet", {})
        content_details = item.get("contentDetails", {})
        related_playlists = content_details.get("relatedPlaylists", {})
        uploads_playlist_id = related_playlists.get("uploads")

        if not uploads_playlist_id:
            # Fallback for standard uploads playlist ID if not provided:
            # YouTube channel UC... has uploads playlist UU...
            channel_id = item["id"]
            if channel_id.startswith("UC"):
                uploads_playlist_id = "UU" + channel_id[2:]
            else:
                raise YouTubeAPIError("Could not retrieve uploads playlist for this channel.")

        thumbnails = snippet.get("thumbnails", {})
        thumb_url = (
            thumbnails.get("high", {}).get("url") or
            thumbnails.get("medium", {}).get("url") or
            thumbnails.get("default", {}).get("url") or ""
        )

        handle = snippet.get("customUrl", "")
        if handle and not handle.startswith("@"):
            handle = f"@{handle}"
        elif not handle and query_type == "handle":
            handle = f"@{value.lstrip('@')}"

        return {
            "id": item["id"],
            "title": snippet.get("title", "Untitled Channel"),
            "handle": handle,
            "thumbnail": thumb_url,
            "uploads_playlist_id": uploads_playlist_id
        }

    def fetch_channel_videos(self, channel_id: str, uploads_playlist_id: str,
                             existing_video_ids: Optional[Set[str]] = None,
                             max_videos: Optional[int] = 200,
                             shorts_max_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Fetches videos from the channel's uploads playlist using playlistItems.list,
        stopping early if an existing video is reached (for incremental sync),
        then enriches the videos with details using videos.list in batches of 50.
        """
        existing_ids = existing_video_ids or set()
        video_ids_to_fetch: List[str] = []
        page_token = None
        reached_existing = False

        # 1. Fetch items from playlistItems.list
        while True:
            params: Dict[str, Any] = {
                "part": "contentDetails,snippet",
                "playlistId": uploads_playlist_id,
                "maxResults": 50
            }
            if page_token:
                params["pageToken"] = page_token

            data = self._get("playlistItems", params)
            items = data.get("items", [])

            if not items:
                break

            for item in items:
                vid = item.get("contentDetails", {}).get("videoId")
                if not vid:
                    continue

                # Incremental sync: stop once we encounter a video we already have
                if vid in existing_ids:
                    reached_existing = True
                    break

                video_ids_to_fetch.append(vid)

                # Check max_videos limit if set
                if max_videos and len(video_ids_to_fetch) >= max_videos:
                    break

            if reached_existing:
                logger.info("Reached already-stored video for channel %s; stopping pagination.", channel_id)
                break

            if max_videos and len(video_ids_to_fetch) >= max_videos:
                logger.info("Reached max_videos limit (%s) for channel %s.", max_videos, channel_id)
                break

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        if not video_ids_to_fetch:
            return []

        # 2. Enrich with videos.list in batches of 50
        enriched_videos: List[Dict[str, Any]] = []
        batch_size = 50

        for i in range(0, len(video_ids_to_fetch), batch_size):
            batch = video_ids_to_fetch[i:i + batch_size]
            v_params = {
                "part": "snippet,contentDetails,status,liveStreamingDetails",
                "id": ",".join(batch)
            }
            v_data = self._get("videos", v_params)

            for item in v_data.get("items", []):
                vid = item["id"]
                snippet = item.get("snippet", {})
                content_details = item.get("contentDetails", {})
                status = item.get("status", {})
                live_details = item.get("liveStreamingDetails")

                # Duration
                duration_iso = content_details.get("duration", "PT0S")
                duration_sec = parse_iso8601_duration(duration_iso)

                # Live status
                live_broadcast_content = snippet.get("liveBroadcastContent", "none")
                if live_broadcast_content in ("live", "upcoming"):
                    live_status = live_broadcast_content
                elif live_details:
                    if "actualEndTime" not in live_details and "actualStartTime" in live_details:
                        live_status = "live"
                    elif "scheduledStartTime" in live_details and "actualStartTime" not in live_details:
                        live_status = "upcoming"
                    else:
                        live_status = "none"
                else:
                    live_status = "none"

                # Embeddable
                embeddable = 1 if status.get("embeddable", True) else 0

                # Shorts classification: duration <= shorts_max_seconds and not live/upcoming
                is_short = 1 if (duration_sec > 0 and duration_sec <= shorts_max_seconds and live_status == "none") else 0

                # Thumbnail selection: prefer maxres > standard > high > medium > default
                thumbs = snippet.get("thumbnails", {})
                thumbnail_url = (
                    thumbs.get("maxres", {}).get("url") or
                    thumbs.get("standard", {}).get("url") or
                    thumbs.get("high", {}).get("url") or
                    thumbs.get("medium", {}).get("url") or
                    thumbs.get("default", {}).get("url") or ""
                )

                enriched_videos.append({
                    "id": vid,
                    "channel_id": channel_id,
                    "title": snippet.get("title", "Untitled Video"),
                    "description": snippet.get("description", ""),
                    "thumbnail": thumbnail_url,
                    "published_at": snippet.get("publishedAt", ""),
                    "duration_seconds": duration_sec,
                    "embeddable": embeddable,
                    "live_status": live_status,
                    "is_short": is_short
                })

        return enriched_videos
