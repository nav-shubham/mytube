import re
import time
import logging
from urllib.parse import urlparse, parse_qs
from typing import Optional, Dict, Any, List, Set, Tuple
import requests

from database import record_quota_usage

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

class YouTubePlaylistNotFoundError(YouTubeAPIError):
    """Raised when a playlist could not be found"""
    pass

class YouTubeVideoNotFoundError(YouTubeAPIError):
    """Raised when a video could not be found"""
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


def parse_url_target(raw_input: str) -> Dict[str, Any]:
    """
    Auto-detects whether the input is a channel, playlist, single video, or ambiguous (both video & playlist).
    Returns a dict with:
      - 'type': 'ambiguous' | 'playlist' | 'video' | 'channel' | 'unknown'
      - relevant keys: 'video_id', 'playlist_id', 'channel_input', 'raw_input'
    """
    cleaned = raw_input.strip()
    if not cleaned:
        return {"type": "unknown", "raw_input": cleaned}

    # Normalize url without leading/trailing whitespace
    url_target = cleaned
    if not url_target.startswith("http://") and not url_target.startswith("https://") and ("youtube.com" in url_target or "youtu.be" in url_target):
        url_target = "https://" + url_target

    parsed = urlparse(url_target)
    qs = parse_qs(parsed.query)

    # Check for watch URL with both v= and list=
    v_param = qs.get("v", [None])[0]
    list_param = qs.get("list", [None])[0]

    # Bare video ID: 11 characters
    if re.fullmatch(r'[a-zA-Z0-9_-]{11}', cleaned) and not cleaned.startswith("PL") and not cleaned.startswith("UC"):
        return {"type": "video", "video_id": cleaned, "raw_input": cleaned}

    # Bare playlist ID: starts with PL or OLAK or length >= 12
    if re.fullmatch(r'(?:PL|OLAK5uy_)[a-zA-Z0-9_-]+', cleaned):
        return {"type": "playlist", "playlist_id": cleaned, "raw_input": cleaned}

    # YouTube URL handling
    if parsed.netloc and any(d in parsed.netloc.lower() for d in ("youtube.com", "youtu.be")):
        path = parsed.path

        # Ambiguous check: watch URL containing BOTH v= and list=
        if v_param and list_param and list_param.startswith("PL"):
            return {
                "type": "ambiguous",
                "video_id": v_param,
                "playlist_id": list_param,
                "raw_input": cleaned
            }

        # Playlist URL: /playlist?list=...
        if list_param:
            return {"type": "playlist", "playlist_id": list_param, "raw_input": cleaned}

        # Watch URL: /watch?v=...
        if v_param:
            return {"type": "video", "video_id": v_param, "raw_input": cleaned}

        # youtu.be/VIDEO_ID
        if "youtu.be" in parsed.netloc.lower():
            vid = path.strip("/").split("/")[0].split("?")[0]
            if vid and re.fullmatch(r'[a-zA-Z0-9_-]{11}', vid):
                if list_param and list_param.startswith("PL"):
                    return {
                        "type": "ambiguous",
                        "video_id": vid,
                        "playlist_id": list_param,
                        "raw_input": cleaned
                    }
                return {"type": "video", "video_id": vid, "raw_input": cleaned}

        # /shorts/VIDEO_ID
        match_shorts = re.search(r'/shorts/([a-zA-Z0-9_-]{11})', path)
        if match_shorts:
            return {"type": "video", "video_id": match_shorts.group(1), "raw_input": cleaned}

        # /embed/VIDEO_ID
        match_embed = re.search(r'/embed/([a-zA-Z0-9_-]{11})', path)
        if match_embed:
            return {"type": "video", "video_id": match_embed.group(1), "raw_input": cleaned}

        # Channel URL: /channel/UC... or /@handle
        if "/channel/" in path or "/@" in path or "/c/" in path or "/user/" in path:
            return {"type": "channel", "channel_input": cleaned, "raw_input": cleaned}

    # Handle bare channel handles or UC... IDs
    if cleaned.startswith("@") or re.fullmatch(r'UC[a-zA-Z0-9_-]{22}', cleaned):
        return {"type": "channel", "channel_input": cleaned, "raw_input": cleaned}

    # Default fallback: check if looks like channel input
    return {"type": "channel", "channel_input": cleaned, "raw_input": cleaned}


class YouTubeClient:
    BASE_URL = "https://www.googleapis.com/youtube/v3"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or ""
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "MyTube/1.0"})

    def has_api_key(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and self.api_key != "your_youtube_api_key_here")

    def _get(self, endpoint: str, params: Dict[str, Any], max_retries: int = 3) -> Dict[str, Any]:
        if not self.has_api_key():
            raise YouTubeInvalidKeyError("YouTube API key is missing or not configured in .env.")

        request_params = dict(params)
        request_params["key"] = self.api_key

        retries = 0
        resp = None

        while True:
            try:
                resp = self.session.get(f"{self.BASE_URL}/{endpoint}", params=request_params, timeout=15)
                if resp.status_code == 200:
                    try:
                        record_quota_usage(1)
                    except Exception as q_err:
                        logger.debug("Error recording quota: %s", q_err)
                    return resp.json()

                if 500 <= resp.status_code < 600:
                    if retries < max_retries:
                        retries += 1
                        sleep_time = 2 ** (retries - 1)
                        logger.warning("YouTube API 5xx error (%s). Retrying in %ss (attempt %s/%s)...",
                                       resp.status_code, sleep_time, retries, max_retries)
                        time.sleep(sleep_time)
                        continue

                break

            except requests.RequestException as e:
                if retries < max_retries:
                    retries += 1
                    sleep_time = 2 ** (retries - 1)
                    logger.warning("Network error when calling %s (%s). Retrying in %ss (attempt %s/%s)...",
                                   endpoint, e, sleep_time, retries, max_retries)
                    time.sleep(sleep_time)
                    continue
                logger.error("Network error when calling YouTube API endpoint %s after %s retries: %s", endpoint, max_retries, e)
                raise YouTubeAPIError(f"Network error communicating with YouTube: {e}") from e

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
            params["forHandle"] = value.lstrip("@")
            data = self._get("channels", params)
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

    def fetch_playlist_details(self, playlist_id: str) -> Dict[str, Any]:
        """
        Fetches playlist title, channel details, and thumbnail using playlists.list (1 unit).
        """
        params = {
            "part": "snippet,contentDetails",
            "id": playlist_id
        }
        data = self._get("playlists", params)
        items = data.get("items", [])
        if not items:
            raise YouTubePlaylistNotFoundError(f"Could not find YouTube playlist with ID '{playlist_id}'.")

        item = items[0]
        snippet = item.get("snippet", {})
        thumbs = snippet.get("thumbnails", {})
        thumb_url = (
            thumbs.get("high", {}).get("url") or
            thumbs.get("medium", {}).get("url") or
            thumbs.get("default", {}).get("url") or ""
        )

        return {
            "id": item["id"],
            "title": snippet.get("title", "Untitled Playlist"),
            "channel_id": snippet.get("channelId", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "thumbnail": thumb_url
        }

    def fetch_playlist_videos(self, playlist_id: str,
                              existing_video_ids: Optional[Set[str]] = None,
                              full_sync: bool = False,
                              shorts_max_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Fetches videos in a playlist using playlistItems.list and enriches them in batches with videos.list.
        Skips private/deleted videos.
        """
        existing_ids = existing_video_ids or set()
        items_to_fetch: List[Dict[str, Any]] = []
        page_token = None
        current_pos = 0

        while True:
            params: Dict[str, Any] = {
                "part": "snippet,contentDetails",
                "playlistId": playlist_id,
                "maxResults": 50
            }
            if page_token:
                params["pageToken"] = page_token

            data = self._get("playlistItems", params)
            items = data.get("items", [])
            if not items:
                break

            reached_existing = False
            for item in items:
                snippet = item.get("snippet", {})
                content_details = item.get("contentDetails", {})
                vid = content_details.get("videoId") or snippet.get("resourceId", {}).get("videoId")

                # Skip private / deleted videos
                title = snippet.get("title", "")
                if not vid or title in ("Private video", "Deleted video"):
                    continue

                if not full_sync and vid in existing_ids:
                    reached_existing = True
                    break

                pos = snippet.get("position", current_pos)
                current_pos += 1

                items_to_fetch.append({
                    "id": vid,
                    "position": pos
                })

            if reached_existing:
                logger.info("Reached existing video in playlist %s; stopping pagination.", playlist_id)
                break

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        if not items_to_fetch:
            return []

        # Enrich with videos.list
        pos_map = {item["id"]: item["position"] for item in items_to_fetch}
        video_ids = [item["id"] for item in items_to_fetch]
        enriched = self._enrich_videos(video_ids, shorts_max_seconds)

        for v in enriched:
            v["position"] = pos_map.get(v["id"], 0)

        return enriched

    def fetch_playlist_page(self, playlist_id: str,
                            page_token: Optional[str] = None,
                            shorts_max_seconds: int = 60) -> Dict[str, Any]:
        """
        Fetches one page (up to 50 items) from a playlist or uploads playlist,
        records quota, and enriches items with videos.list.
        Returns:
            {
                "items": List[Dict[str, Any]],
                "next_page_token": Optional[str],
                "total_results": int
            }
        """
        params: Dict[str, Any] = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50
        }
        if page_token:
            params["pageToken"] = page_token

        data = self._get("playlistItems", params)
        page_info = data.get("pageInfo", {})
        total_results = page_info.get("totalResults", 0)
        next_page_token = data.get("nextPageToken")

        raw_items = data.get("items", [])
        items_to_fetch: List[Dict[str, Any]] = []
        for item in raw_items:
            snippet = item.get("snippet", {})
            content_details = item.get("contentDetails", {})
            vid = content_details.get("videoId") or snippet.get("resourceId", {}).get("videoId")
            title = snippet.get("title", "")
            if not vid or title in ("Private video", "Deleted video"):
                continue
            pos = snippet.get("position", 0)
            items_to_fetch.append({"id": vid, "position": pos})

        if not items_to_fetch:
            return {
                "items": [],
                "next_page_token": next_page_token,
                "total_results": total_results
            }

        pos_map = {item["id"]: item["position"] for item in items_to_fetch}
        video_ids = [item["id"] for item in items_to_fetch]
        enriched = self._enrich_videos(video_ids, shorts_max_seconds)
        for v in enriched:
            v["position"] = pos_map.get(v["id"], 0)

        return {
            "items": enriched,
            "next_page_token": next_page_token,
            "total_results": total_results
        }

    def fetch_single_video(self, video_id: str, shorts_max_seconds: int = 60) -> Dict[str, Any]:
        """
        Fetches full details for a single video using videos.list (1 unit).
        """
        enriched = self._enrich_videos([video_id], shorts_max_seconds)
        if not enriched:
            raise YouTubeVideoNotFoundError(f"Could not find YouTube video with ID '{video_id}'. It may be private or deleted.")
        return enriched[0]

    def _enrich_videos(self, video_ids: List[str], shorts_max_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Enriches a list of video IDs in batches of 50 using videos.list.
        """
        enriched: List[Dict[str, Any]] = []
        batch_size = 50

        for i in range(0, len(video_ids), batch_size):
            batch = video_ids[i:i + batch_size]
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

                duration_iso = content_details.get("duration", "PT0S")
                duration_sec = parse_iso8601_duration(duration_iso)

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

                embeddable = 1 if status.get("embeddable", True) else 0
                is_short = 1 if (duration_sec > 0 and duration_sec <= shorts_max_seconds and live_status == "none") else 0

                thumbs = snippet.get("thumbnails", {})
                thumbnail_url = (
                    thumbs.get("maxres", {}).get("url") or
                    thumbs.get("standard", {}).get("url") or
                    thumbs.get("high", {}).get("url") or
                    thumbs.get("medium", {}).get("url") or
                    thumbs.get("default", {}).get("url") or ""
                )

                enriched.append({
                    "id": vid,
                    "channel_id": snippet.get("channelId", ""),
                    "channel_title": snippet.get("channelTitle", ""),
                    "title": snippet.get("title", "Untitled Video"),
                    "description": snippet.get("description", ""),
                    "thumbnail": thumbnail_url,
                    "published_at": snippet.get("publishedAt", ""),
                    "duration_seconds": duration_sec,
                    "embeddable": embeddable,
                    "live_status": live_status,
                    "is_short": is_short
                })

        return enriched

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
                vid = item.get("contentDetails", {}).get("videoId") or item.get("snippet", {}).get("resourceId", {}).get("videoId")
                if not vid:
                    continue

                if vid in existing_ids:
                    reached_existing = True
                    break

                video_ids_to_fetch.append(vid)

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

        return self._enrich_videos(video_ids_to_fetch, shorts_max_seconds)
