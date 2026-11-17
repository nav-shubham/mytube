import os
import unittest
import json

# Set DB_FILE to temporary test DB before importing
TEST_DB = "test_mytube.db"
os.environ["DB_FILE"] = TEST_DB
os.environ["TESTING"] = "1"
os.environ["YOUTUBE_API_KEY"] = "mock_test_key"

import database
from youtube import parse_iso8601_duration, parse_channel_input
import app as flask_app


class TestMyTube(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        db_path = database.get_db_path()
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except Exception:
                pass

    def setUp(self):
        database.init_db()
        self.client = flask_app.app.test_client()

    def test_duration_parser(self):
        self.assertEqual(parse_iso8601_duration("PT45S"), 45)
        self.assertEqual(parse_iso8601_duration("PT1M15S"), 75)
        self.assertEqual(parse_iso8601_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso8601_duration("P1DT2H"), 93600)
        self.assertEqual(parse_iso8601_duration(""), 0)

    def test_channel_input_parser(self):
        t, v = parse_channel_input("https://www.youtube.com/@mkbhd")
        self.assertEqual(t, "handle")
        self.assertEqual(v, "mkbhd")

        t, v = parse_channel_input("@veritasium")
        self.assertEqual(t, "handle")
        self.assertEqual(v, "veritasium")

        t, v = parse_channel_input("https://www.youtube.com/channel/UCBJycsmduvYEL83R_U4JriQ")
        self.assertEqual(t, "id")
        self.assertEqual(v, "UCBJycsmduvYEL83R_U4JriQ")

        t, v = parse_channel_input("UCBJycsmduvYEL83R_U4JriQ")
        self.assertEqual(t, "id")
        self.assertEqual(v, "UCBJycsmduvYEL83R_U4JriQ")

    def test_db_channel_and_videos(self):
        # Add channel
        ch = database.add_channel(
            channel_id="UCtest1",
            title="Tech Channel",
            handle="@tech",
            thumbnail="https://example.com/thumb.jpg",
            uploads_playlist_id="UUtest1",
            group_name="Technology",
            max_videos=200
        )
        self.assertEqual(ch["title"], "Tech Channel")

        # Upsert video
        vids = [{
            "id": "vid101",
            "channel_id": "UCtest1",
            "title": "Introduction to Python 3.12",
            "description": "Learn python programming",
            "thumbnail": "https://example.com/vid1.jpg",
            "published_at": "2026-01-10T12:00:00Z",
            "duration_seconds": 600,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 0
        }, {
            "id": "vid102",
            "channel_id": "UCtest1",
            "title": "Quick Python Tip",
            "description": "Short tip",
            "thumbnail": "https://example.com/vid2.jpg",
            "published_at": "2026-01-11T12:00:00Z",
            "duration_seconds": 45,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 1
        }]
        database.upsert_videos(vids)

        # Query videos without shorts
        res = database.get_videos(include_shorts=False)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["videos"][0]["id"], "vid101")

        # Query videos with shorts
        res_with_shorts = database.get_videos(include_shorts=True)
        self.assertEqual(res_with_shorts["total"], 2)

        # Search videos by title
        res_search = database.get_videos(search_query="Python 3.12", include_shorts=True)
        self.assertEqual(res_search["total"], 1)
        self.assertEqual(res_search["videos"][0]["id"], "vid101")

        # Watch state update
        database.set_watch_state("vid101", watched=True, progress_seconds=600)
        video_detail = database.get_video("vid101")
        self.assertEqual(video_detail["watched"], 1)
        self.assertEqual(video_detail["progress_seconds"], 600)

        # Unwatched only filter
        res_unwatched = database.get_videos(unwatched_only=True, include_shorts=True)
        self.assertEqual(res_unwatched["total"], 1)
        self.assertEqual(res_unwatched["videos"][0]["id"], "vid102")

        # Watch later toggle
        database.add_watch_later("vid101")
        res_later = database.get_videos(watch_later_only=True, include_shorts=True)
        self.assertEqual(res_later["total"], 1)
        self.assertEqual(res_later["videos"][0]["id"], "vid101")

        database.remove_watch_later("vid101")
        res_later_empty = database.get_videos(watch_later_only=True, include_shorts=True)
        self.assertEqual(res_later_empty["total"], 0)

    def test_api_endpoints(self):
        # Test index page
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)

        # Test channels page
        resp = self.client.get("/channels")
        self.assertEqual(resp.status_code, 200)

        # Test api/channels
        resp = self.client.get("/api/channels")
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.data)
        self.assertIn("channels", data)

        # Test api/sync/status
        resp = self.client.get("/api/sync/status")
        self.assertEqual(resp.status_code, 200)
        status_data = json.loads(resp.data)
        self.assertIn("is_syncing", status_data)

    def test_channel_crud_and_cascade(self):
        # 1. Add channel via database
        database.add_channel(
            channel_id="UCcrud1",
            title="Channel For Deletion",
            handle="@crud",
            thumbnail="https://example.com/thumb.jpg",
            uploads_playlist_id="UUcrud1",
            group_name="OldGroup",
            max_videos=100
        )
        database.upsert_videos([{
            "id": "crud_vid_1",
            "channel_id": "UCcrud1",
            "title": "Temporary Video",
            "published_at": "2026-01-01T00:00:00Z",
            "duration_seconds": 120,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 0
        }])
        database.set_watch_state("crud_vid_1", watched=True, progress_seconds=120)
        database.add_watch_later("crud_vid_1")

        # 2. Patch channel via API
        patch_resp = self.client.patch("/api/channels/UCcrud1", json={
            "group_name": "NewGroup",
            "max_videos": 350
        })
        self.assertEqual(patch_resp.status_code, 200)
        ch_updated = database.get_channel("UCcrud1")
        self.assertEqual(ch_updated["group_name"], "NewGroup")
        self.assertEqual(ch_updated["max_videos"], 350)

        # 3. Video details API endpoint
        detail_resp = self.client.get("/api/videos/crud_vid_1")
        self.assertEqual(detail_resp.status_code, 200)
        detail_data = json.loads(detail_resp.data)
        self.assertEqual(detail_data["video"]["id"], "crud_vid_1")
        self.assertEqual(detail_data["video"]["watched"], 1)
        self.assertEqual(detail_data["video"]["in_watch_later"], 1)

        # 4. Watch state API endpoint
        watch_resp = self.client.post("/api/watch/crud_vid_1", json={
            "watched": False,
            "progress_seconds": 45
        })
        self.assertEqual(watch_resp.status_code, 200)
        v_check = database.get_video("crud_vid_1")
        self.assertEqual(v_check["watched"], 0)
        self.assertEqual(v_check["progress_seconds"], 45)

        # 5. Watch later API toggle
        wl_del_resp = self.client.delete("/api/watch-later/crud_vid_1")
        self.assertEqual(wl_del_resp.status_code, 200)
        v_check = database.get_video("crud_vid_1")
        self.assertEqual(v_check["in_watch_later"], 0)

        # 6. Delete channel via API
        del_resp = self.client.delete("/api/channels/UCcrud1")
        self.assertEqual(del_resp.status_code, 200)
        self.assertIsNone(database.get_channel("UCcrud1"))
        self.assertIsNone(database.get_video("crud_vid_1"))


if __name__ == "__main__":
    unittest.main()
