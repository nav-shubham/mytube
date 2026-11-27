import os
import unittest
import json

# Set DB_FILE to temporary test DB before importing
TEST_DB = "test_mytube.db"
os.environ["DB_FILE"] = TEST_DB
os.environ["TESTING"] = "1"
os.environ["YOUTUBE_API_KEY"] = "mock_test_key"

import database
from youtube import parse_iso8601_duration, parse_channel_input, parse_url_target, YouTubeClient
from smart_search import transliterate_devanagari, normalize_text, phonetic_code, parse_search_query, SmartSearchEngine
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
        conn = database.get_db()
        with conn:
            conn.execute("DELETE FROM playlist_videos")
            conn.execute("DELETE FROM single_videos")
            conn.execute("DELETE FROM watch_state")
            conn.execute("DELETE FROM watch_later")
            conn.execute("DELETE FROM search_docs")
            conn.execute("DELETE FROM saved_searches")
            conn.execute("DELETE FROM videos")
            conn.execute("DELETE FROM channels")
            conn.execute("DELETE FROM playlists")
            conn.execute("DELETE FROM quota_usage")
        conn.close()
        self.client = flask_app.app.test_client()

    def test_duration_parser(self):
        self.assertEqual(parse_iso8601_duration("PT45S"), 45)
        self.assertEqual(parse_iso8601_duration("PT1M15S"), 75)
        self.assertEqual(parse_iso8601_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso8601_duration("P1DT2H"), 93600)
        self.assertEqual(parse_iso8601_duration(""), 0)

    def test_youtube_client_enrich_videos(self):
        yt = YouTubeClient(api_key="mock_key")
        mock_response = {
            "items": [
                {
                    "id": "vid_test_123",
                    "snippet": {
                        "channelId": "UC_huberman",
                        "channelTitle": "Andrew Huberman",
                        "title": "Sleep Protocol",
                        "description": "How to optimize sleep",
                        "thumbnails": {"default": {"url": "http://thumb.jpg"}},
                        "publishedAt": "2024-01-01T00:00:00Z"
                    },
                    "contentDetails": {
                        "duration": "PT1H30M"
                    },
                    "status": {
                        "embeddable": True
                    }
                }
            ]
        }
        with unittest.mock.patch.object(yt, "_get", return_value=mock_response):
            enriched = yt._enrich_videos(["vid_test_123"])
            self.assertEqual(len(enriched), 1)
            self.assertEqual(enriched[0]["id"], "vid_test_123")
            self.assertEqual(enriched[0]["title"], "Sleep Protocol")
            self.assertEqual(enriched[0]["duration_seconds"], 5400)
            self.assertEqual(enriched[0]["channel_title"], "Andrew Huberman")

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

    def test_url_target_parser(self):
        # Playlist URL
        r1 = parse_url_target("https://www.youtube.com/playlist?list=PL1234567890abcdef")
        self.assertEqual(r1["type"], "playlist")
        self.assertEqual(r1["playlist_id"], "PL1234567890abcdef")

        # Bare playlist ID
        r2 = parse_url_target("PL1234567890abcdef")
        self.assertEqual(r2["type"], "playlist")
        self.assertEqual(r2["playlist_id"], "PL1234567890abcdef")

        # Watch URL with video only
        r3 = parse_url_target("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s")
        self.assertEqual(r3["type"], "video")
        self.assertEqual(r3["video_id"], "dQw4w9WgXcQ")

        # youtu.be link
        r4 = parse_url_target("https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(r4["type"], "video")
        self.assertEqual(r4["video_id"], "dQw4w9WgXcQ")

        # Shorts link
        r5 = parse_url_target("https://www.youtube.com/shorts/dQw4w9WgXcQ")
        self.assertEqual(r5["type"], "video")
        self.assertEqual(r5["video_id"], "dQw4w9WgXcQ")

        # Embed link
        r6 = parse_url_target("https://www.youtube.com/embed/dQw4w9WgXcQ")
        self.assertEqual(r6["type"], "video")
        self.assertEqual(r6["video_id"], "dQw4w9WgXcQ")

        # Bare video ID (11 chars)
        r7 = parse_url_target("dQw4w9WgXcQ")
        self.assertEqual(r7["type"], "video")
        self.assertEqual(r7["video_id"], "dQw4w9WgXcQ")

        # Ambiguous URL (both v= and list=)
        r8 = parse_url_target("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLrEnWoR732-BHrPp_QLgkMNVNwtczJRLt")
        self.assertEqual(r8["type"], "ambiguous")
        self.assertEqual(r8["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(r8["playlist_id"], "PLrEnWoR732-BHrPp_QLgkMNVNwtczJRLt")

        # Channel handle
        r9 = parse_url_target("https://www.youtube.com/@mkbhd")
        self.assertEqual(r9["type"], "channel")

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

    def test_playlists_and_single_videos_lifecycle(self):
        # 1. Add Playlist
        pl = database.add_playlist(
            playlist_id="PL_test_123",
            title="Python Tutorial Playlist",
            channel_id="UCother_ch",
            channel_title="Other Channel",
            thumbnail="https://example.com/pl_thumb.jpg",
            group_name="Education"
        )
        self.assertEqual(pl["title"], "Python Tutorial Playlist")

        # 2. Add videos to playlist
        pl_vids = [
            {
                "id": "pl_vid_1",
                "channel_id": "UCother_ch",
                "channel_title": "Other Channel",
                "title": "Tutorial Lesson 1",
                "published_at": "2026-02-01T00:00:00Z",
                "duration_seconds": 300,
                "embeddable": 1,
                "live_status": "none",
                "is_short": 0,
                "position": 0
            },
            {
                "id": "shared_vid",
                "channel_id": "UCother_ch",
                "channel_title": "Other Channel",
                "title": "Shared Useful Video",
                "published_at": "2026-02-02T00:00:00Z",
                "duration_seconds": 500,
                "embeddable": 1,
                "live_status": "none",
                "is_short": 0,
                "position": 1
            }
        ]
        database.sync_playlist_videos("PL_test_123", pl_vids, full_sync=True)

        # Verify playlist queue
        queue = database.get_playlist_queue("PL_test_123")
        self.assertEqual(len(queue), 2)
        self.assertEqual(queue[0]["id"], "pl_vid_1")
        self.assertEqual(queue[1]["id"], "shared_vid")

        # 3. Add single video (that shares "shared_vid")
        saved_v = database.add_single_video({
            "id": "shared_vid",
            "channel_id": "UCother_ch",
            "channel_title": "Other Channel",
            "title": "Shared Useful Video",
            "published_at": "2026-02-02T00:00:00Z",
            "duration_seconds": 500,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 0
        }, group_name="Favorites")
        self.assertIsNotNone(saved_v)

        # 4. Also add a standalone saved short video
        database.add_single_video({
            "id": "saved_short_1",
            "channel_id": "UCrandom_ch",
            "channel_title": "Random Channel",
            "title": "Standalone Short",
            "published_at": "2026-02-03T00:00:00Z",
            "duration_seconds": 30,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 1
        }, group_name="Shorts")

        # 5. Shared video deduplication on Home:
        # "shared_vid" belongs to both PL_test_123 and single_videos, but must only appear ONCE in result
        home_res = database.get_videos()
        video_ids = [v["id"] for v in home_res["videos"]]
        self.assertEqual(video_ids.count("shared_vid"), 1)

        # 6. Source filtering:
        # Playlists source:
        pl_source_res = database.get_videos(source="playlists")
        pl_ids = [v["id"] for v in pl_source_res["videos"]]
        self.assertIn("pl_vid_1", pl_ids)
        self.assertIn("shared_vid", pl_ids)
        self.assertNotIn("saved_short_1", pl_ids)

        # Saved source:
        saved_source_res = database.get_videos(source="saved")
        saved_ids = [v["id"] for v in saved_source_res["videos"]]
        self.assertIn("shared_vid", saved_ids)
        self.assertIn("saved_short_1", saved_ids)
        self.assertNotIn("pl_vid_1", saved_ids)

        # Verify shorts filtering exemption for saved single videos:
        # Even with include_shorts=False, saved_short_1 should appear in saved videos
        saved_no_shorts = database.get_videos(source="saved", include_shorts=False)
        saved_no_shorts_ids = [v["id"] for v in saved_no_shorts["videos"]]
        self.assertIn("saved_short_1", saved_no_shorts_ids)

        # 7. Safe Deletion & Cascade Isolation:
        # Remove playlist: "shared_vid" is still referenced by single_videos, so it MUST NOT be deleted!
        database.delete_playlist("PL_test_123")
        self.assertIsNone(database.get_playlist("PL_test_123"))
        # pl_vid_1 had no other source, so it should be deleted
        self.assertIsNone(database.get_video("pl_vid_1"))
        # shared_vid is still in single_videos, so it MUST remain
        self.assertIsNotNone(database.get_video("shared_vid"))

        # Now remove shared_vid from single_videos
        database.remove_single_video("shared_vid")
        # Since it's no longer in any source, it should be deleted
        self.assertIsNone(database.get_video("shared_vid"))

    def test_smart_add_and_duplicate_api(self):
        # 1. Ambiguous watch link: contains both v= and list=
        resp = self.client.post("/api/add", json={
            "input": "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890abcdef"
        })
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.data)
        self.assertTrue(data.get("ambiguous"))
        self.assertEqual(data.get("video_id"), "dQw4w9WgXcQ")
        self.assertEqual(data.get("playlist_id"), "PL1234567890abcdef")

        # 2. Duplicate friendly response:
        # Pre-seed a channel
        database.add_channel(
            channel_id="UCdup1",
            title="Duplicate Test Channel",
            handle="@dup",
            thumbnail="",
            uploads_playlist_id="UUdup1"
        )
        # Re-adding returns friendly duplicate message with already_added: True
        # We can mock yt_client.resolve_channel
        import app
        original_resolve = app.yt_client.resolve_channel
        try:
            app.yt_client.resolve_channel = lambda raw: {
                "id": "UCdup1",
                "title": "Duplicate Test Channel",
                "handle": "@dup",
                "thumbnail": "",
                "uploads_playlist_id": "UUdup1"
            }
            dup_resp = self.client.post("/api/channels", json={"input": "@dup"})
            self.assertEqual(dup_resp.status_code, 200)
            dup_data = json.loads(dup_resp.data)
            self.assertTrue(dup_data.get("already_added"))
            self.assertIn("already in your channels", dup_data.get("message"))
        finally:
            app.yt_client.resolve_channel = original_resolve

    def test_backfill_database_state_and_summary(self):
        # 1. Add a test channel and playlist
        ch = database.add_channel(
            channel_id="UC_bf_1",
            title="Backfill Channel 1",
            handle="@bf1",
            thumbnail="",
            uploads_playlist_id="UU_bf_1"
        )
        self.assertEqual(ch["backfill_status"], "pending")

        pl = database.add_playlist(
            playlist_id="PL_bf_1",
            title="Backfill Playlist 1",
            channel_id="UC_bf_1",
            channel_title="Backfill Channel 1",
            thumbnail=""
        )
        self.assertEqual(pl["backfill_status"], "pending")

        # 2. Check pending backfill targets
        targets = database.get_pending_backfill_targets()
        target_ids = [t["id"] for t in targets]
        self.assertIn("UC_bf_1", target_ids)
        self.assertIn("PL_bf_1", target_ids)

        # 3. Update progress (first batch: 50 fetched, next token 'token_page_2', total 120)
        updated = database.update_backfill_progress(
            target_type="channel",
            target_id="UC_bf_1",
            status="running",
            next_page_token="token_page_2",
            fetched_count_delta=50,
            total_count=120
        )
        self.assertTrue(updated)

        ch_after = database.get_channel("UC_bf_1")
        self.assertEqual(ch_after["backfill_status"], "running")
        self.assertEqual(ch_after["backfill_next_page_token"], "token_page_2")
        self.assertEqual(ch_after["backfill_fetched_count"], 50)
        self.assertEqual(ch_after["backfill_total_count"], 120)

        # 4. Mark done
        database.update_backfill_progress(
            target_type="channel",
            target_id="UC_bf_1",
            status="done",
            next_page_token=None,
            fetched_count_delta=70,
            total_count=120
        )
        ch_done = database.get_channel("UC_bf_1")
        self.assertEqual(ch_done["backfill_status"], "done")
        self.assertIsNone(ch_done["backfill_next_page_token"])
        self.assertEqual(ch_done["backfill_fetched_count"], 120)

        # UC_bf_1 should no longer be in pending targets
        targets_now = database.get_pending_backfill_targets()
        self.assertNotIn("UC_bf_1", [t["id"] for t in targets_now])

        # 5. Reset target backfill (e.g. user clicked "Backfill now")
        database.reset_target_backfill("channel", "UC_bf_1")
        ch_reset = database.get_channel("UC_bf_1")
        self.assertEqual(ch_reset["backfill_status"], "pending")
        targets_reset = database.get_pending_backfill_targets()
        self.assertIn("UC_bf_1", [t["id"] for t in targets_reset])

        # 6. Check summary
        summary = database.get_backfill_summary()
        self.assertIn("channels", summary)
        self.assertIn("playlists", summary)
        self.assertGreaterEqual(summary["total_items"], 2)

    def test_quota_tracking(self):
        initial = database.get_today_quota_usage()
        database.record_quota_usage(15)
        database.record_quota_usage(35)
        after = database.get_today_quota_usage()
        self.assertEqual(after, initial + 50)

    def test_backfill_api_endpoints(self):
        # GET /api/config
        cfg_resp = self.client.get("/api/config")
        self.assertEqual(cfg_resp.status_code, 200)
        cfg = json.loads(cfg_resp.data)
        self.assertIn("backfill_enabled", cfg)
        self.assertIn("backfill_daily_quota", cfg)

        # GET /api/backfill/status
        st_resp = self.client.get("/api/backfill/status")
        self.assertEqual(st_resp.status_code, 200)
        st = json.loads(st_resp.data)
        self.assertIn("status", st)
        self.assertIn("quota_limit", st)
        self.assertIn("summary", st)

        # POST /api/backfill/pause
        pause_resp = self.client.post("/api/backfill/pause")
        self.assertEqual(pause_resp.status_code, 200)
        p_data = json.loads(pause_resp.data)
        self.assertTrue(p_data["status"]["is_paused"])

        # POST /api/backfill/resume
        resume_resp = self.client.post("/api/backfill/resume")
        self.assertEqual(resume_resp.status_code, 200)
        r_data = json.loads(resume_resp.data)
        self.assertFalse(r_data["status"]["is_paused"])

        # Prioritize channel
        database.add_channel(
            channel_id="UC_prio_1",
            title="Priority Channel",
            handle="@prio",
            thumbnail="",
            uploads_playlist_id="UU_prio_1"
        )
        prio_resp = self.client.post("/api/channels/UC_prio_1/backfill")
        self.assertEqual(prio_resp.status_code, 200)
        self.assertTrue(json.loads(prio_resp.data).get("success"))

        # Prioritize playlist
        database.add_playlist(
            playlist_id="PL_prio_1",
            title="Priority Playlist",
            channel_id="UC_prio_1",
            channel_title="Priority Channel",
            thumbnail=""
        )
        prio_pl_resp = self.client.post("/api/playlists/PL_prio_1/backfill")
        self.assertEqual(prio_pl_resp.status_code, 200)
        self.assertTrue(json.loads(prio_pl_resp.data).get("success"))

    def test_backfill_manager_process_batch(self):
        from backfill_manager import BackfillManager
        from unittest.mock import MagicMock

        # Mock YouTubeClient
        mock_yt = MagicMock()
        mock_yt.has_api_key.return_value = True

        # Simulate 2 pages of results:
        # Page 1 returns 2 videos and token 'tok_2'
        # Page 2 returns 1 video and token None (exhausted)
        page1_vids = [
            {
                "id": "bf_vid_1", "channel_id": "UC_mgr_1", "channel_title": "Mgr Channel",
                "title": "Mgr Vid 1", "description": "", "thumbnail": "",
                "published_at": "2024-01-01T00:00:00Z", "duration_seconds": 120,
                "embeddable": 1, "live_status": "none", "is_short": 0
            },
            {
                "id": "bf_vid_2", "channel_id": "UC_mgr_1", "channel_title": "Mgr Channel",
                "title": "Mgr Vid 2", "description": "", "thumbnail": "",
                "published_at": "2024-01-02T00:00:00Z", "duration_seconds": 180,
                "embeddable": 1, "live_status": "none", "is_short": 0
            }
        ]
        page2_vids = [
            {
                "id": "bf_vid_3", "channel_id": "UC_mgr_1", "channel_title": "Mgr Channel",
                "title": "Mgr Vid 3", "description": "", "thumbnail": "",
                "published_at": "2024-01-03T00:00:00Z", "duration_seconds": 240,
                "embeddable": 1, "live_status": "none", "is_short": 0
            }
        ]

        def mock_fetch_page(playlist_id, page_token=None, shorts_max_seconds=60):
            if page_token is None:
                return {"items": page1_vids, "next_page_token": "tok_2", "total_results": 3}
            elif page_token == "tok_2":
                return {"items": page2_vids, "next_page_token": None, "total_results": 3}
            return {"items": [], "next_page_token": None, "total_results": 3}

        mock_yt.fetch_playlist_page.side_effect = mock_fetch_page

        database.add_channel(
            channel_id="UC_mgr_1",
            title="Mgr Channel",
            handle="@mgr",
            thumbnail="",
            uploads_playlist_id="UU_mgr_1"
        )

        mgr = BackfillManager(
            youtube_client=mock_yt,
            enabled=True,
            pages_per_batch=4,
            delay_seconds=0,
            batch_pause_seconds=0,
            daily_quota=6000
        )

        target = {
            "type": "channel",
            "id": "UC_mgr_1",
            "title": "Mgr Channel",
            "playlist_id": "UU_mgr_1",
            "backfill_next_page_token": None
        }

        # Run one batch (since pages_per_batch=4, it should fetch page 1 and page 2, reaching done!)
        mgr._process_batch(target)

        # Check DB
        ch = database.get_channel("UC_mgr_1")
        self.assertEqual(ch["backfill_status"], "done")
        self.assertEqual(ch["backfill_fetched_count"], 3)
        self.assertEqual(ch["backfill_total_count"], 3)

        # Check videos exist in database
        self.assertIsNotNone(database.get_video("bf_vid_1"))
        self.assertIsNotNone(database.get_video("bf_vid_2"))
        self.assertIsNotNone(database.get_video("bf_vid_3"))

    def test_smart_search_normalization_and_transliteration(self):
        # Devanagari transliteration
        gyan_translit = transliterate_devanagari("ज्ञान")
        self.assertIn("gyan", gyan_translit.lower())

        tax_translit = transliterate_devanagari("टैक्स")
        self.assertIn("taik", tax_translit.lower())

        # Split joins and normalization
        norm1 = normalize_text("Ind AS 116: Leases & Accounting!")
        self.assertIn("indas", norm1)
        self.assertIn("116", norm1)
        self.assertIn("leases", norm1)
        self.assertNotIn("&", norm1)
        self.assertNotIn("!", norm1)

        norm2 = normalize_text("Generate E-Way Bill in Tally Prime")
        self.assertIn("eway", norm2)
        self.assertIn("tallyprime", norm2)

    def test_smart_search_phonetic_normalization(self):
        # Sound-alikes
        code_gyaan = phonetic_code("gyaan")
        code_gyan = phonetic_code("gyan")
        self.assertEqual(code_gyaan, code_gyan)

        code_sutra = phonetic_code("sutra")
        code_sootra = phonetic_code("sootra")
        self.assertEqual(code_sutra, code_sootra)

        code_phone = phonetic_code("phone")
        code_fone = phonetic_code("fone")
        self.assertEqual(code_phone, code_fone)

    def test_smart_search_query_parsing(self):
        parsed = parse_search_query('"ind as 116" audit -basics channel:ca_guru unwatched duration:>30m after:2024-01-01')
        self.assertIn("indas 116", parsed.exact_phrases)
        self.assertIn("basics", parsed.excluded_words)
        self.assertEqual(parsed.filters["channel"], "ca guru")
        self.assertEqual(parsed.filters["status"], "unwatched")
        self.assertEqual(parsed.filters["min_duration"], 1800)
        self.assertEqual(parsed.filters["after"], "2024-01-01")

        # Test duration < 10m
        parsed_dur = parse_search_query("accounting duration:<10m")
        self.assertEqual(parsed_dur.filters["max_duration"], 600)

    def test_smart_search_ranking_and_typo_tolerance(self):
        engine = SmartSearchEngine()
        synonyms_map = database.get_synonyms_map()

        docs = [
            {
                "video_id": "v_audit",
                "title_norm": normalize_text("Comprehensive Auditing Standards and Assurance SA 700"),
                "channel_norm": normalize_text("Audit Academy"),
                "playlists_norm": normalize_text("CA Final Audit"),
                "desc_norm": normalize_text("In-depth audit report checklist and reconciliation procedures."),
                "raw_title": "Comprehensive Auditing Standards and Assurance SA 700",
                "raw_channel": "Audit Academy",
                "thumbnail": "",
                "published_at": "2024-05-01T12:00:00Z",
                "duration_seconds": 1800,
                "embeddable": 1,
                "live_status": "none",
                "is_short": 0,
                "watched": 0,
                "progress_seconds": 0,
                "in_watch_later": 0
            },
            {
                "video_id": "v_tax",
                "title_norm": normalize_text("Direct Tax and Income Tax Return ITR Filing 2026"),
                "channel_norm": normalize_text("Tax Guru"),
                "playlists_norm": normalize_text("Income Tax"),
                "desc_norm": normalize_text("Complete guide to income tax computations and TDS."),
                "raw_title": "Direct Tax and Income Tax Return ITR Filing 2026",
                "raw_channel": "Tax Guru",
                "thumbnail": "",
                "published_at": "2024-05-01T12:00:00Z",
                "duration_seconds": 1800,
                "embeddable": 1,
                "live_status": "none",
                "is_short": 0,
                "watched": 0,
                "progress_seconds": 0,
                "in_watch_later": 0
            },
            {
                "video_id": "v_leases",
                "title_norm": normalize_text("Ind AS 116 Lease Accounting and Depreciation"),
                "channel_norm": normalize_text("Accounts Pro"),
                "playlists_norm": normalize_text("Financial Reporting"),
                "desc_norm": normalize_text("Depreciation schedule, right of use asset, and lease liability."),
                "raw_title": "Ind AS 116 Lease Accounting and Depreciation",
                "raw_channel": "Accounts Pro",
                "thumbnail": "",
                "published_at": "2024-05-01T12:00:00Z",
                "duration_seconds": 1800,
                "embeddable": 1,
                "live_status": "none",
                "is_short": 0,
                "watched": 0,
                "progress_seconds": 0,
                "in_watch_later": 0
            }
        ]

        # 1. Typo search: "audti" should match "v_audit" highest
        res_typo = engine.search("audti", docs, synonyms_map=synonyms_map)
        self.assertGreater(len(res_typo["results"]), 0)
        self.assertEqual(res_typo["results"][0]["id"], "v_audit")

        # 2. Severe typo / Hinglish: "deprecashun" or "deprecation" -> matches "v_leases"
        res_depre = engine.search("deprecation", docs, synonyms_map=synonyms_map)
        self.assertGreater(len(res_depre["results"]), 0)
        self.assertEqual(res_depre["results"][0]["id"], "v_leases")

        # 3. Synonym matching: "ITR" matches Tax doc
        res_itr = engine.search("ITR", docs, synonyms_map=synonyms_map)
        self.assertGreater(len(res_itr["results"]), 0)
        self.assertEqual(res_itr["results"][0]["id"], "v_tax")

        # 4. Hindi kar -> matches tax
        res_kar = engine.search("kar", docs, synonyms_map=synonyms_map)
        self.assertGreater(len(res_kar["results"]), 0)
        self.assertEqual(res_kar["results"][0]["id"], "v_tax")

    def test_smart_search_api_and_features(self):
        # Insert channel and videos
        database.add_channel(
            channel_id="UC_srch_1",
            title="Search Academy",
            handle="@searchacad",
            thumbnail="",
            uploads_playlist_id="UU_srch_1"
        )
        database.upsert_videos([{
            "id": "vid_srch_audit",
            "channel_id": "UC_srch_1",
            "channel_title": "Search Academy",
            "title": "Mastering Audit Reports and Standards",
            "description": "Auditing review and reconciliation techniques.",
            "thumbnail": "",
            "published_at": "2024-05-01T12:00:00Z",
            "duration_seconds": 1800,
            "embeddable": 1,
            "live_status": "none",
            "is_short": 0
        }])

        # Sync/Index in search_mgr
        flask_app.search_mgr.index_single_video("vid_srch_audit")
        flask_app.search_mgr._refresh_in_memory_state()

        # 1. Search API endpoint
        res = self.client.get("/api/search?q=audti")
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        self.assertIn("results", data)
        self.assertGreaterEqual(data["total"], 1)
        self.assertEqual(data["results"][0]["id"], "vid_srch_audit")
        self.assertIn("highlight_tokens", data["results"][0])

        # 2. Suggest API endpoint
        res_sug = self.client.get("/api/search/suggest?q=Search")
        self.assertEqual(res_sug.status_code, 200)
        sug_data = json.loads(res_sug.data)
        self.assertIn("suggestions", sug_data)
        self.assertTrue(any(s["type"] == "channel" for s in sug_data["suggestions"]))

        # 3. Status API endpoint
        res_status = self.client.get("/api/search/status")
        self.assertEqual(res_status.status_code, 200)
        status_data = json.loads(res_status.data)
        self.assertIn("indexed_docs", status_data)
        self.assertEqual(status_data["indexed_docs"], 1)

        # 4. Synonyms API endpoints
        # POST
        res_syn_post = self.client.post("/api/synonyms", json={"term": "audit", "alias": "parikshan"})
        self.assertEqual(res_syn_post.status_code, 201)
        syn_info = json.loads(res_syn_post.data)
        syn_id = syn_info["synonym"]["id"]

        # GET
        res_syn_get = self.client.get("/api/synonyms")
        self.assertEqual(res_syn_get.status_code, 200)
        all_syns = json.loads(res_syn_get.data)["synonyms"]
        self.assertTrue(any(s["id"] == syn_id for s in all_syns))

        # DELETE
        res_syn_del = self.client.delete(f"/api/synonyms/{syn_id}")
        self.assertEqual(res_syn_del.status_code, 200)

        # 5. Saved Searches API endpoints
        res_ss_post = self.client.post("/api/saved-searches", json={"name": "My Audit Search", "query": "audit"})
        self.assertEqual(res_ss_post.status_code, 201)
        ss_info = json.loads(res_ss_post.data)["saved_search"]
        ss_id = ss_info["id"]

        res_ss_get = self.client.get("/api/saved-searches")
        self.assertEqual(res_ss_get.status_code, 200)
        all_ss = json.loads(res_ss_get.data)["saved_searches"]
        self.assertTrue(any(s["id"] == ss_id for s in all_ss))

        res_ss_del = self.client.delete(f"/api/saved-searches/{ss_id}")
        self.assertEqual(res_ss_del.status_code, 200)


if __name__ == "__main__":
    unittest.main()
