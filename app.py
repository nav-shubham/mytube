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

from database import (
    init_db,
    get_channels,
    get_channel,
    add_channel,
    update_channel,
    delete_channel,
    get_videos,
    get_video,
    get_more_from_channel,
    get_latest_from_my_channels,
    set_watch_state,
    add_watch_later,
    remove_watch_later
)
from youtube import (
    YouTubeClient,
    YouTubeAPIError,
    YouTubeQuotaExceededError,
    YouTubeChannelNotFoundError,
    YouTubeInvalidKeyError
)
from sync_manager import SyncManager

# Initialize Database
init_db()

# Initialize YouTube client and Sync manager
yt_client = YouTubeClient(api_key=YOUTUBE_API_KEY)
sync_mgr = SyncManager(
    youtube_client=yt_client,
    refresh_minutes=REFRESH_MINUTES,
    shorts_max_seconds=SHORTS_MAX_SECONDS
)

# Start background sync thread if not in testing mode
if os.environ.get("TESTING") != "1":
    sync_mgr.start_background_loop()

app = Flask(__name__)

# Template context processor for global variables
@app.context_processor
def inject_globals():
    return {
        "has_api_key": yt_client.has_api_key(),
        "sync_status": sync_mgr.get_status(),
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
        # If video not yet in DB, we can still render player if ID looks valid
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
    return render_template("watch.html", video=video)

@app.route("/channels")
def channels_page():
    return render_template("channels.html")


# ----------------- JSON API ROUTES ----------------- #

@app.route("/api/config", methods=["GET"])
def api_config():
    return jsonify({
        "has_api_key": yt_client.has_api_key(),
        "refresh_minutes": REFRESH_MINUTES,
        "shorts_max_seconds": SHORTS_MAX_SECONDS
    })

@app.route("/api/videos", methods=["GET"])
def api_videos():
    channel_id = request.args.get("channel")
    group_name = request.args.get("group")
    unwatched_raw = request.args.get("unwatched", "0").lower()
    unwatched_only = unwatched_raw in ("1", "true", "yes")

    shorts_raw = request.args.get("shorts", "0").lower()
    include_shorts = shorts_raw in ("1", "true", "yes")

    watch_later_raw = request.args.get("watch_later", "0").lower()
    watch_later_only = watch_later_raw in ("1", "true", "yes")

    date_range = request.args.get("range", "all")
    search_query = request.args.get("q", "").strip()

    try:
        page = max(1, int(request.args.get("page", 1)))
        limit = min(100, max(1, int(request.args.get("limit", 30))))
    except ValueError:
        page, limit = 1, 30

    result = get_videos(
        channel_id=channel_id,
        group_name=group_name,
        unwatched_only=unwatched_only,
        include_shorts=include_shorts,
        date_range=date_range,
        search_query=search_query,
        watch_later_only=watch_later_only,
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

    return jsonify({
        "video": video,
        "more_from_channel": more_from_channel,
        "latest_from_my_channels": latest_from_channels
    })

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

    channel = add_channel(
        channel_id=resolved["id"],
        title=resolved["title"],
        handle=resolved["handle"],
        thumbnail=resolved["thumbnail"],
        uploads_playlist_id=resolved["uploads_playlist_id"],
        group_name=group_name,
        max_videos=max_videos
    )

    # Trigger immediate sync for this newly added channel
    sync_mgr.trigger_sync(channel_id=resolved["id"])

    return jsonify({
        "message": f"Channel '{channel['title']}' added successfully. Initial sync started.",
        "channel": channel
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
        return jsonify({"success": True, "message": f"Channel '{ch['title']}' and its videos were removed."})
    return jsonify({"error": "Failed to delete channel"}), 500

@app.route("/api/sync", methods=["POST"])
def api_trigger_sync():
    if not yt_client.has_api_key():
        return jsonify({"error": "YouTube API key is missing in .env."}), 400

    started = sync_mgr.trigger_sync()
    if started:
        return jsonify({"success": True, "message": "Channel sync started in background."})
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
        print("  Syncing and adding channels will be paused until key is added.")
    else:
        print("  [+] YouTube API Key configured.")
    print("=" * 60)

    app.run(host=HOST, port=PORT, debug=False)
