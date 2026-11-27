import os
import sys
import logging
from datetime import datetime, timezone
from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify, abort

# Load .env file
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("mytube")

# App configurations
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "5000"))
REFRESH_MINUTES = int(os.environ.get("REFRESH_MINUTES", "60"))
SHORTS_MAX_SECONDS = int(os.environ.get("SHORTS_MAX_SECONDS", "60"))
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()

# Backfill configurations
BACKFILL_ENABLED = os.environ.get("BACKFILL_ENABLED", "true").lower() in ("1", "true", "yes")
BACKFILL_PAGES_PER_BATCH = int(os.environ.get("BACKFILL_PAGES_PER_BATCH", "4"))
BACKFILL_DELAY_SECONDS = int(os.environ.get("BACKFILL_DELAY_SECONDS", "5"))
BACKFILL_BATCH_PAUSE_SECONDS = int(os.environ.get("BACKFILL_BATCH_PAUSE_SECONDS", "60"))
BACKFILL_DAILY_QUOTA = int(os.environ.get("BACKFILL_DAILY_QUOTA", "6000"))

# Search configurations
SEMANTIC_SEARCH = os.environ.get("SEMANTIC_SEARCH", "false").lower() in ("1", "true", "yes")
SEARCH_MIN_SCORE = float(os.environ.get("SEARCH_MIN_SCORE", "0.25"))

from database import (
    init_db,
    get_channels,
    get_channel,
    add_channel,
    update_channel,
    delete_channel,
    get_playlists,
    get_playlist,
    add_playlist,
    update_playlist,
    delete_playlist,
    get_playlist_queue,
    add_single_video,
    get_single_videos,
    remove_single_video,
    get_videos,
    get_video,
    get_more_from_channel,
    get_latest_from_my_channels,
    set_watch_state,
    add_watch_later,
    remove_watch_later,
    get_backfill_summary,
    get_synonyms,
    add_synonym,
    delete_synonym,
    get_saved_searches,
    add_saved_search,
    delete_saved_search
)
from youtube import (
    YouTubeClient,
    parse_url_target,
    parse_channel_input,
    YouTubeAPIError,
    YouTubeQuotaExceededError,
    YouTubeChannelNotFoundError,
    YouTubePlaylistNotFoundError,
    YouTubeVideoNotFoundError,
    YouTubeInvalidKeyError
)
from sync_manager import SyncManager
from backfill_manager import BackfillManager
from search_manager import SearchIndexManager

# Initialize Database
init_db()

# Initialize YouTube client, Sync manager, Backfill manager, and Search manager
yt_client = YouTubeClient(api_key=YOUTUBE_API_KEY)
search_mgr = SearchIndexManager(
    semantic_enabled=SEMANTIC_SEARCH,
    min_score=SEARCH_MIN_SCORE
)
sync_mgr = SyncManager(
    youtube_client=yt_client,
    refresh_minutes=REFRESH_MINUTES,
    shorts_max_seconds=SHORTS_MAX_SECONDS,
    on_videos_synced=lambda vids: search_mgr.trigger_index()
)
backfill_mgr = BackfillManager(
    youtube_client=yt_client,
    enabled=BACKFILL_ENABLED,
    pages_per_batch=BACKFILL_PAGES_PER_BATCH,
    delay_seconds=BACKFILL_DELAY_SECONDS,
    batch_pause_seconds=BACKFILL_BATCH_PAUSE_SECONDS,
    daily_quota=BACKFILL_DAILY_QUOTA,
    shorts_max_seconds=SHORTS_MAX_SECONDS,
    on_batch_complete=lambda vids: search_mgr.trigger_index()
)

# Start background sync, backfill & search threads if not in testing mode
if os.environ.get("TESTING") != "1":
    sync_mgr.start_background_loop()
    backfill_mgr.start()
    search_mgr.start()

app = Flask(__name__)

# Template context processor for global variables
@app.context_processor
def inject_globals():
    return {
        "has_api_key": yt_client.has_api_key(),
        "sync_status": sync_mgr.get_status(),
        "backfill_status": backfill_mgr.get_status(),
        "current_year": datetime.now().year
    }

# ----------------- HTML PAGE ROUTES ----------------- #

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/watch/<video_id>")
def watch(video_id: str):
    video = get_video(video_id)
    if not video:
        video = {
            "id": video_id,
            "title": f"Video {video_id}",
            "description": "",
            "channel_id": "",
            "channel_title": "Unknown Channel",
            "published_at": "",
            "duration_seconds": 0,
            "embeddable": 1,
            "watched": 0,
            "progress_seconds": 0,
            "in_watch_later": 0
        }

    playlist_id = request.args.get("playlist") or request.args.get("list")
    playlist_info = None
    playlist_queue = []
    if playlist_id:
        playlist_info = get_playlist(playlist_id)
        playlist_queue = get_playlist_queue(playlist_id)

    return render_template(
        "watch.html",
        video=video,
        playlist=playlist_info,
        playlist_queue=playlist_queue
    )

@app.route("/channels")
def channels_page():
    return render_template("channels.html")


# ----------------- JSON API ROUTES ----------------- #

@app.route("/api/config", methods=["GET"])
def api_config():
    return jsonify({
        "has_api_key": yt_client.has_api_key(),
        "refresh_minutes": REFRESH_MINUTES,
        "shorts_max_seconds": SHORTS_MAX_SECONDS,
        "backfill_enabled": BACKFILL_ENABLED,
        "backfill_pages_per_batch": BACKFILL_PAGES_PER_BATCH,
        "backfill_delay_seconds": BACKFILL_DELAY_SECONDS,
        "backfill_batch_pause_seconds": BACKFILL_BATCH_PAUSE_SECONDS,
        "backfill_daily_quota": BACKFILL_DAILY_QUOTA
    })

@app.route("/api/videos", methods=["GET"])
def api_videos():
    channel_id = request.args.get("channel")
    playlist_id = request.args.get("playlist") or request.args.get("list")
    group_name = request.args.get("group")
    source = request.args.get("source")

    saved_raw = request.args.get("saved", "0").lower()
    saved_only = saved_raw in ("1", "true", "yes")

    unwatched_raw = request.args.get("unwatched", "0").lower()
    unwatched_only = unwatched_raw in ("1", "true", "yes")

    shorts_raw = request.args.get("shorts", "0").lower()
    include_shorts = shorts_raw in ("1", "true", "yes")

    watch_later_raw = request.args.get("watch_later", "0").lower()
    watch_later_only = watch_later_raw in ("1", "true", "yes")

    date_range = request.args.get("range", "all")
    search_query = request.args.get("q", "").strip()
    sort = request.args.get("sort")

    try:
        page = max(1, int(request.args.get("page", 1)))
        limit = min(100, max(1, int(request.args.get("limit", 30))))
    except ValueError:
        page, limit = 1, 30

    result = get_videos(
        channel_id=channel_id,
        playlist_id=playlist_id,
        group_name=group_name,
        source=source,
        saved_only=saved_only,
        unwatched_only=unwatched_only,
        include_shorts=include_shorts,
        date_range=date_range,
        search_query=search_query,
        watch_later_only=watch_later_only,
        sort=sort,
        page=page,
        limit=limit
    )
    return jsonify(result)

@app.route("/api/videos/<video_id>", methods=["GET"])
def api_video_detail(video_id: str):
    video = get_video(video_id)
    if not video:
        return jsonify({"error": "Video not found in database"}), 404

    channel_id = video["channel_id"]
    more_from_channel = get_more_from_channel(channel_id, video_id, limit=8)
    latest_from_channels = get_latest_from_my_channels(video_id, exclude_channel_id=channel_id, limit=8)

    playlist_id = request.args.get("playlist") or request.args.get("list")
    playlist_queue = get_playlist_queue(playlist_id) if playlist_id else []

    return jsonify({
        "video": video,
        "more_from_channel": more_from_channel,
        "latest_from_my_channels": latest_from_channels,
        "playlist_queue": playlist_queue
    })

# Channels
@app.route("/api/channels", methods=["GET"])
def api_get_channels():
    channels = get_channels()
    return jsonify({"channels": channels})

@app.route("/api/channels", methods=["POST"])
def api_add_channel():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is not configured in .env."}), 400

    data = request.get_json(silent=True) or {}
    raw_input = data.get("input") or data.get("url") or data.get("handle") or ""
    raw_input = raw_input.strip()

    if not raw_input:
        return jsonify({"error": "Channel URL, handle, or ID is required."}), 400

    group_name = data.get("group_name", "General").strip() or "General"
    try:
        max_videos = int(data.get("max_videos", 200))
    except (ValueError, TypeError):
        max_videos = 200

    try:
        resolved = yt_client.resolve_channel(raw_input)
    except YouTubeChannelNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except YouTubeQuotaExceededError as e:
        return jsonify({"error": str(e)}), 429
    except YouTubeInvalidKeyError as e:
        return jsonify({"error": str(e)}), 400
    except YouTubeAPIError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        logger.exception("Unexpected error resolving channel: %s", e)
        return jsonify({"error": f"Failed to resolve channel: {e}"}), 500

    # Duplicate check
    existing = get_channel(resolved["id"])
    if existing:
        return jsonify({
            "message": f"Channel '{existing['title']}' is already in your channels.",
            "channel": existing,
            "already_added": True
        }), 200

    channel = add_channel(
        channel_id=resolved["id"],
        title=resolved["title"],
        handle=resolved["handle"],
        thumbnail=resolved["thumbnail"],
        uploads_playlist_id=resolved["uploads_playlist_id"],
        group_name=group_name,
        max_videos=max_videos
    )

    sync_mgr.trigger_sync(channel_id=resolved["id"])

    return jsonify({
        "message": f"Channel '{channel['title']}' added successfully. Initial sync started.",
        "channel": channel,
        "already_added": False
    }), 201

@app.route("/api/channels/<channel_id>", methods=["PATCH"])
def api_update_channel(channel_id: str):
    data = request.get_json(silent=True) or {}
    group_name = data.get("group_name")
    max_videos = data.get("max_videos")

    if max_videos is not None:
        try:
            max_videos = int(max_videos)
        except (ValueError, TypeError):
            max_videos = None

    updated = update_channel(channel_id, group_name=group_name, max_videos=max_videos)
    if not updated:
        return jsonify({"error": "Channel not found or no changes made."}), 404

    return jsonify({"success": True, "channel": get_channel(channel_id)})

@app.route("/api/channels/<channel_id>", methods=["DELETE"])
def api_delete_channel(channel_id: str):
    ch = get_channel(channel_id)
    if not ch:
        return jsonify({"error": "Channel not found"}), 404

    deleted = delete_channel(channel_id)
    if deleted:
        return jsonify({"success": True, "message": f"Channel '{ch['title']}' removed."})
    return jsonify({"error": "Failed to delete channel"}), 500

# Playlists
@app.route("/api/playlists", methods=["GET"])
def api_get_playlists():
    playlists = get_playlists()
    return jsonify({"playlists": playlists})

@app.route("/api/playlists", methods=["POST"])
def api_add_playlist():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is not configured in .env."}), 400

    data = request.get_json(silent=True) or {}
    raw_input = (data.get("input") or data.get("url") or data.get("playlist_id") or "").strip()
    if not raw_input:
        return jsonify({"error": "Playlist URL or ID is required."}), 400

    group_name = data.get("group_name", "Playlists").strip() or "Playlists"

    parsed_info = parse_url_target(raw_input)
    playlist_id = parsed_info.get("playlist_id") or raw_input

    # Duplicate check
    existing = get_playlist(playlist_id)
    if existing:
        return jsonify({
            "message": f"Playlist '{existing['title']}' is already in your playlists.",
            "playlist": existing,
            "already_added": True
        }), 200

    try:
        details = yt_client.fetch_playlist_details(playlist_id)
    except YouTubePlaylistNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except YouTubeQuotaExceededError as e:
        return jsonify({"error": str(e)}), 429
    except YouTubeInvalidKeyError as e:
        return jsonify({"error": str(e)}), 400
    except YouTubeAPIError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        logger.exception("Unexpected error fetching playlist details: %s", e)
        return jsonify({"error": f"Failed to fetch playlist: {e}"}), 500

    playlist = add_playlist(
        playlist_id=details["id"],
        title=details["title"],
        channel_id=details.get("channel_id", ""),
        channel_title=details.get("channel_title", ""),
        thumbnail=details.get("thumbnail", ""),
        group_name=group_name
    )

    # Trigger immediate sync for this playlist
    sync_mgr.trigger_sync(playlist_id=details["id"], full_history=True)

    return jsonify({
        "message": f"Playlist '{playlist['title']}' added successfully. Initial sync started.",
        "playlist": playlist,
        "already_added": False
    }), 201

@app.route("/api/playlists/<playlist_id>", methods=["PATCH"])
def api_update_playlist(playlist_id: str):
    data = request.get_json(silent=True) or {}
    group_name = data.get("group_name")
    updated = update_playlist(playlist_id, group_name=group_name)
    if not updated:
        return jsonify({"error": "Playlist not found or no changes made."}), 404
    return jsonify({"success": True, "playlist": get_playlist(playlist_id)})

@app.route("/api/playlists/<playlist_id>", methods=["DELETE"])
def api_delete_playlist(playlist_id: str):
    pl = get_playlist(playlist_id)
    if not pl:
        return jsonify({"error": "Playlist not found"}), 404
    deleted = delete_playlist(playlist_id)
    if deleted:
        return jsonify({"success": True, "message": f"Playlist '{pl['title']}' removed."})
    return jsonify({"error": "Failed to delete playlist"}), 500

@app.route("/api/playlists/<playlist_id>/sync", methods=["POST"])
def api_sync_playlist(playlist_id: str):
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is missing in .env."}), 400
    pl = get_playlist(playlist_id)
    if not pl:
        return jsonify({"error": "Playlist not found"}), 404

    full_history = request.args.get("full", "false").lower() in ("1", "true", "yes")
    started = sync_mgr.trigger_sync(playlist_id=playlist_id, full_history=full_history)
    if started:
        mode = "Full sync" if full_history else "Sync"
        return jsonify({"success": True, "message": f"{mode} started for playlist '{pl['title']}'."})
    else:
        return jsonify({"success": False, "message": "A sync is already in progress."}), 409

# Single / Saved Videos
@app.route("/api/saved-videos", methods=["GET"])
def api_get_saved_videos():
    return jsonify({"saved_videos": get_single_videos()})

@app.route("/api/saved-videos", methods=["POST"])
def api_add_saved_video():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is not configured in .env."}), 400

    data = request.get_json(silent=True) or {}
    raw_input = (data.get("input") or data.get("url") or data.get("video_id") or "").strip()
    if not raw_input:
        return jsonify({"error": "Video URL or ID is required."}), 400

    group_name = data.get("group_name", "Saved").strip() or "Saved"

    parsed_info = parse_url_target(raw_input)
    video_id = parsed_info.get("video_id") or raw_input

    # Duplicate check in single_videos
    existing = get_video(video_id)
    if existing and existing.get("is_saved"):
        return jsonify({
            "message": f"Video '{existing['title']}' is already in your saved videos.",
            "video": existing,
            "already_added": True
        }), 200

    try:
        video_data = yt_client.fetch_single_video(video_id, SHORTS_MAX_SECONDS)
    except YouTubeVideoNotFoundError as e:
        return jsonify({"error": str(e)}), 404
    except YouTubeQuotaExceededError as e:
        return jsonify({"error": str(e)}), 429
    except YouTubeInvalidKeyError as e:
        return jsonify({"error": str(e)}), 400
    except YouTubeAPIError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        logger.exception("Unexpected error fetching single video: %s", e)
        return jsonify({"error": f"Failed to fetch video: {e}"}), 500

    saved = add_single_video(video_data, group_name)
    return jsonify({
        "message": f"Video '{saved['title']}' saved successfully.",
        "video": saved,
        "already_added": False
    }), 201

@app.route("/api/saved-videos/<video_id>", methods=["DELETE"])
def api_remove_saved_video(video_id: str):
    v = get_video(video_id)
    if not v:
        return jsonify({"error": "Video not found"}), 404
    removed = remove_single_video(video_id)
    if removed:
        return jsonify({"success": True, "message": f"Video '{v['title']}' removed from saved videos."})
    return jsonify({"error": "Failed to remove saved video"}), 500

# Smart Paste
@app.route("/api/add", methods=["POST"])
def api_smart_add():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is not configured in .env."}), 400

    data = request.get_json(silent=True) or {}
    raw_input = (data.get("input") or data.get("url") or "").strip()
    if not raw_input:
        return jsonify({"error": "Link or identifier is required."}), 400

    group_name = data.get("group_name", "").strip()
    target_type = data.get("target_type")  # optional: 'video', 'playlist', 'channel'

    parsed = parse_url_target(raw_input)

    # If ambiguous and no target_type chosen yet, ask client to choose
    if parsed["type"] == "ambiguous" and not target_type:
        return jsonify({
            "ambiguous": True,
            "video_id": parsed["video_id"],
            "playlist_id": parsed["playlist_id"],
            "message": "This link contains both a video and a playlist. Choose which one to add."
        }), 200

    chosen_type = target_type or parsed["type"]

    if chosen_type == "playlist":
        pl_id = parsed.get("playlist_id") or raw_input
        # Check duplicate
        existing = get_playlist(pl_id)
        if existing:
            return jsonify({
                "type": "playlist",
                "message": f"Playlist '{existing['title']}' is already in your playlists.",
                "item": existing,
                "already_added": True
            }), 200
        try:
            details = yt_client.fetch_playlist_details(pl_id)
            playlist = add_playlist(
                playlist_id=details["id"],
                title=details["title"],
                channel_id=details.get("channel_id", ""),
                channel_title=details.get("channel_title", ""),
                thumbnail=details.get("thumbnail", ""),
                group_name=group_name or "Playlists"
            )
            sync_mgr.trigger_sync(playlist_id=details["id"], full_history=True)
            return jsonify({
                "type": "playlist",
                "message": f"Playlist '{playlist['title']}' added! Syncing videos in background...",
                "item": playlist,
                "already_added": False
            }), 201
        except Exception as e:
            return jsonify({"error": str(e)}), 400

    elif chosen_type == "video":
        vid = parsed.get("video_id") or raw_input
        existing = get_video(vid)
        if existing and existing.get("is_saved"):
            return jsonify({
                "type": "video",
                "message": f"Video '{existing['title']}' is already in your saved videos.",
                "item": existing,
                "already_added": True
            }), 200
        try:
            video_data = yt_client.fetch_single_video(vid, SHORTS_MAX_SECONDS)
            saved = add_single_video(video_data, group_name or "Saved")
            return jsonify({
                "type": "video",
                "message": f"Video '{saved['title']}' added to saved videos.",
                "item": saved,
                "already_added": False
            }), 201
        except Exception as e:
            return jsonify({"error": str(e)}), 400

    else:
        # Default to channel
        ch_input = parsed.get("channel_input") or raw_input
        try:
            resolved = yt_client.resolve_channel(ch_input)
            existing = get_channel(resolved["id"])
            if existing:
                return jsonify({
                    "type": "channel",
                    "message": f"Channel '{existing['title']}' is already in your channels.",
                    "item": existing,
                    "already_added": True
                }), 200
            channel = add_channel(
                channel_id=resolved["id"],
                title=resolved["title"],
                handle=resolved["handle"],
                thumbnail=resolved["thumbnail"],
                uploads_playlist_id=resolved["uploads_playlist_id"],
                group_name=group_name or "General",
                max_videos=200
            )
            sync_mgr.trigger_sync(channel_id=resolved["id"])
            return jsonify({
                "type": "channel",
                "message": f"Channel '{channel['title']}' added! Syncing latest videos in background...",
                "item": channel,
                "already_added": False
            }), 201
        except Exception as e:
            return jsonify({"error": str(e)}), 400

# Sync
@app.route("/api/sync", methods=["POST"])
def api_trigger_sync():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is missing in .env."}), 400

    started = sync_mgr.trigger_sync()
    if started:
        return jsonify({"success": True, "message": "Sync started in background for all channels and playlists."})
    else:
        return jsonify({"success": False, "message": "A sync is already in progress."}), 409

@app.route("/api/sync/<channel_id>", methods=["POST"])
def api_sync_channel(channel_id: str):
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is missing in .env."}), 400

    ch = get_channel(channel_id)
    if not ch:
        return jsonify({"error": "Channel not found"}), 404

    full_history = request.args.get("full", "false").lower() in ("1", "true", "yes")
    started = sync_mgr.trigger_sync(channel_id=channel_id, full_history=full_history)

    if started:
        mode = "Full history sync" if full_history else "Sync"
        return jsonify({"success": True, "message": f"{mode} started for '{ch['title']}'."})
    else:
        return jsonify({"success": False, "message": "A sync is already in progress."}), 409

@app.route("/api/sync/status", methods=["GET"])
def api_sync_status():
    return jsonify(sync_mgr.get_status())

# Backfill routes
@app.route("/api/backfill/status", methods=["GET"])
def api_backfill_status():
    return jsonify(backfill_mgr.get_status())

@app.route("/api/backfill/pause", methods=["POST"])
def api_backfill_pause():
    backfill_mgr.pause()
    return jsonify({"success": True, "status": backfill_mgr.get_status()})

@app.route("/api/backfill/resume", methods=["POST"])
def api_backfill_resume():
    backfill_mgr.resume()
    return jsonify({"success": True, "status": backfill_mgr.get_status()})

@app.route("/api/channels/<channel_id>/backfill", methods=["POST"])
def api_channel_backfill(channel_id: str):
    ch = get_channel(channel_id)
    if not ch:
        return jsonify({"error": "Channel not found"}), 404
    backfill_mgr.prioritize("channel", channel_id)
    return jsonify({"success": True, "message": f"Channel '{ch['title']}' prioritized for backfill."})

@app.route("/api/playlists/<playlist_id>/backfill", methods=["POST"])
def api_playlist_backfill(playlist_id: str):
    pl = get_playlist(playlist_id)
    if not pl:
        return jsonify({"error": "Playlist not found"}), 404
    backfill_mgr.prioritize("playlist", playlist_id)
    return jsonify({"success": True, "message": f"Playlist '{pl['title']}' prioritized for backfill."})

# ----------------- SMART SEARCH & SYNONYMS ROUTES ----------------- #

@app.route("/api/search", methods=["GET"])
def api_smart_search():
    q = request.args.get("q", "").strip()
    sort = request.args.get("sort", "relevance")
    try:
        page = max(1, int(request.args.get("page", 1)))
        limit = max(1, min(100, int(request.args.get("limit", 24))))
    except (ValueError, TypeError):
        page = 1
        limit = 24

    search_response = search_mgr.search(q, sort=sort)
    all_results = search_response.get("results", [])
    total = len(all_results)

    start_idx = (page - 1) * limit
    end_idx = start_idx + limit
    page_results = all_results[start_idx:end_idx]

    status = search_mgr.get_status()
    indexing_in_progress = status.get("is_indexing", False) or (status.get("pending_videos", 0) > 0)

    return jsonify({
        "results": page_results,
        "total": total,
        "page": page,
        "limit": limit,
        "has_more": end_idx < total,
        "did_you_mean": search_response.get("did_you_mean"),
        "auto_corrected": search_response.get("auto_corrected", False),
        "corrected_query": search_response.get("corrected_query"),
        "original_query": search_response.get("original_query"),
        "ignored_tokens": search_response.get("ignored_tokens", []),
        "indexing_in_progress": indexing_in_progress
    })

@app.route("/api/search/suggest", methods=["GET"])
def api_search_suggest():
    q = request.args.get("q", "")
    suggestions = search_mgr.get_suggestions(q)
    return jsonify({"suggestions": suggestions})

@app.route("/api/search/status", methods=["GET"])
def api_search_status():
    return jsonify(search_mgr.get_status())

@app.route("/api/synonyms", methods=["GET"])
def api_get_synonyms():
    return jsonify({"synonyms": get_synonyms()})

@app.route("/api/synonyms", methods=["POST"])
def api_add_synonym():
    data = request.get_json(silent=True) or {}
    term = (data.get("term") or "").strip()
    alias = (data.get("alias") or "").strip()
    if not term or not alias:
        return jsonify({"error": "Both term and alias are required."}), 400
    syn = add_synonym(term, alias)
    # Refresh vocabulary / in-memory mappings
    search_mgr._refresh_in_memory_state()
    return jsonify({"success": True, "synonym": syn}), 201

@app.route("/api/synonyms/<int:syn_id>", methods=["DELETE"])
def api_delete_synonym(syn_id: int):
    success = delete_synonym(syn_id)
    if not success:
        return jsonify({"error": "Synonym not found."}), 404
    search_mgr._refresh_in_memory_state()
    return jsonify({"success": True})

@app.route("/api/saved-searches", methods=["GET"])
def api_get_saved_searches():
    return jsonify({"saved_searches": get_saved_searches()})

@app.route("/api/saved-searches", methods=["POST"])
def api_add_saved_search():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    query = (data.get("query") or "").strip()
    filters = (data.get("filters") or "").strip()
    if not name or not query:
        return jsonify({"error": "Name and query are required."}), 400
    ss = add_saved_search(name=name, query=query, filters=filters)
    return jsonify({"success": True, "saved_search": ss}), 201

@app.route("/api/saved-searches/<search_id>", methods=["DELETE"])
def api_delete_saved_search(search_id: str):
    success = delete_saved_search(search_id)
    if not success:
        return jsonify({"error": "Saved search not found."}), 404
    return jsonify({"success": True})

# Watch state
@app.route("/api/watch/<video_id>", methods=["POST"])
def api_update_watch_state(video_id: str):
    data = request.get_json(silent=True) or {}
    watched = data.get("watched")
    progress_seconds = data.get("progress_seconds")

    if progress_seconds is not None:
        try:
            progress_seconds = max(0, int(progress_seconds))
        except (ValueError, TypeError):
            progress_seconds = None

    if watched is not None:
        watched = bool(watched)

    res = set_watch_state(video_id, watched=watched, progress_seconds=progress_seconds)
    return jsonify(res)

# Watch later
@app.route("/api/watch-later/<video_id>", methods=["POST"])
def api_add_watch_later(video_id: str):
    success = add_watch_later(video_id)
    return jsonify({"success": success, "in_watch_later": 1})

@app.route("/api/watch-later/<video_id>", methods=["DELETE"])
def api_remove_watch_later(video_id: str):
    success = remove_watch_later(video_id)
    return jsonify({"success": success, "in_watch_later": 0})


if __name__ == "__main__":
    print("=" * 60)
    print("  MyTube — Personal YouTube Feed")
    print(f"  Running on http://{HOST}:{PORT}")
    if not yt_client.has_api_key():
        print("  [!] WARNING: YOUTUBE_API_KEY is not set in .env")
        print("  Syncing and adding channels/playlists will be paused until key is added.")
    else:
        print("  [+] YouTube API Key configured.")
    print("=" * 60)

    app.run(host=HOST, port=PORT, debug=False)
