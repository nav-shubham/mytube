import os
import time
import threading
import logging
from typing import List, Dict, Any, Optional

from database import (
    upsert_search_doc,
    get_search_doc,
    get_unindexed_search_video_ids,
    get_unembedded_search_video_ids,
    update_search_doc_embedding,
    get_all_search_embeddings,
    get_search_docs_data,
    get_candidate_video_ids_fts,
    get_video_raw_search_fields,
    get_all_videos_raw_search_fields,
    get_search_indexing_status,
    get_synonyms_map,
    get_channels,
    get_playlists,
    get_saved_searches
)
from smart_search import (
    normalize_text,
    SmartSearchEngine
)

logger = logging.getLogger("mytube.search_mgr")

class SearchIndexManager:
    """
    Coordinates building and maintaining search documents, background vector embeddings,
    fast candidate retrieval, and query execution.
    """

    def __init__(self, semantic_enabled: bool = False, min_score: float = 0.25):
        self.semantic_enabled = semantic_enabled
        self.min_score = min_score
        self.engine = SmartSearchEngine(min_score=min_score, semantic_enabled=semantic_enabled)

        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        self.is_indexing: bool = False
        self.is_embedding: bool = False
        self.recent_searches: List[str] = []

    def start(self):
        """Starts background indexer thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="MyTubeSearchIndexer", daemon=True)
        self._thread.start()
        logger.info("Search index manager started (semantic_enabled=%s).", self.semantic_enabled)

    def stop(self):
        """Stops background thread."""
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def trigger_index(self):
        """Signals background worker to index any unindexed videos."""
        self._wake_event.set()

    def index_single_video(self, video_id: str) -> bool:
        """Builds normalized search document for a single video and saves to search_docs."""
        raw = get_video_raw_search_fields(video_id)
        if not raw:
            return False

        title_norm = normalize_text(raw.get("title", ""))
        channel_norm = normalize_text(raw.get("channel_title", ""))
        playlists_norm = normalize_text(" ".join(raw.get("playlists", [])))
        desc_norm = normalize_text(raw.get("description", ""))

        upsert_search_doc(
            video_id=video_id,
            title_norm=title_norm,
            channel_norm=channel_norm,
            playlists_norm=playlists_norm,
            desc_norm=desc_norm
        )
        return True

    def index_all_unindexed(self) -> int:
        """Indexes any videos missing from search_docs."""
        unindexed_ids = get_unindexed_search_video_ids()
        if not unindexed_ids:
            return 0

        self.is_indexing = True
        logger.info("Indexing %d unindexed videos for smart search...", len(unindexed_ids))
        count = 0

        for vid in unindexed_ids:
            if self._stop_event.is_set():
                break
            if self.index_single_video(vid):
                count += 1

        self.is_indexing = False
        self._refresh_in_memory_state()
        return count

    def _refresh_in_memory_state(self):
        """Refreshes vocabulary and in-memory embeddings matrix for fast sub-millisecond scoring."""
        try:
            docs = get_search_docs_data()
            self.engine.build_vocabulary(docs)
            if self.semantic_enabled and self.engine.semantic_searcher.is_ready():
                emb_rows = get_all_search_embeddings()
                self.engine.load_embeddings_cache(emb_rows)
        except Exception as e:
            logger.warning("Error refreshing in-memory search state: %s", e)

    def _run_loop(self):
        # Initial index on startup
        time.sleep(2)
        self.index_all_unindexed()
        self._refresh_in_memory_state()

        while not self._stop_event.is_set():
            # 1. Check for unindexed videos
            unindexed_ids = get_unindexed_search_video_ids()
            if unindexed_ids:
                self.index_all_unindexed()

            # 2. Check for unembedded videos if semantic search is enabled
            if self.semantic_enabled and self.engine.semantic_searcher.is_ready():
                unembedded_ids = get_unembedded_search_video_ids(limit=32)
                if unembedded_ids:
                    self.is_embedding = True
                    for vid in unembedded_ids:
                        if self._stop_event.is_set():
                            break
                        raw = get_video_raw_search_fields(vid)
                        if raw:
                            text_to_embed = f"{raw.get('title', '')} {raw.get('channel_title', '')} {' '.join(raw.get('playlists', []))} {raw.get('description', '')[:300]}"
                            vecs = self.engine.semantic_searcher.embed_texts([text_to_embed])
                            if vecs:
                                vec = vecs[0]
                                update_search_doc_embedding(vid, vec.tobytes())
                                self.engine.update_single_embedding(vid, vec)
                    self.is_embedding = False

            # Wait for wake event or timeout
            self._wake_event.wait(timeout=30)
            self._wake_event.clear()

    def record_recent_search(self, query: str):
        q = query.strip()
        if not q:
            return
        with self._lock:
            if q in self.recent_searches:
                self.recent_searches.remove(q)
            self.recent_searches.insert(0, q)
            self.recent_searches = self.recent_searches[:10]

    def get_suggestions(self, partial_query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """
        Returns live dropdown suggestions while typing:
        1. Matching channel names
        2. Matching playlist names
        3. Recent searches
        """
        results: List[Dict[str, Any]] = []
        pq_norm = normalize_text(partial_query)

        # 1. Matching channels
        channels = get_channels()
        for ch in channels:
            ch_norm = normalize_text(ch.get("title", ""))
            handle_norm = normalize_text(ch.get("handle", ""))
            if (pq_norm and (pq_norm in ch_norm or pq_norm in handle_norm)) or not pq_norm:
                results.append({
                    "type": "channel",
                    "id": ch["id"],
                    "title": ch["title"],
                    "subtitle": ch.get("handle", ""),
                    "thumbnail": ch.get("thumbnail", "")
                })
                if len(results) >= 4:
                    break

        # 2. Matching playlists
        playlists = get_playlists()
        for pl in playlists:
            pl_norm = normalize_text(pl.get("title", ""))
            if (pq_norm and pq_norm in pl_norm) or not pq_norm:
                results.append({
                    "type": "playlist",
                    "id": pl["id"],
                    "title": pl["title"],
                    "subtitle": pl.get("channel_title", "Playlist"),
                    "thumbnail": pl.get("thumbnail", "")
                })
                if len(results) >= 7:
                    break

        # 3. Recent searches
        with self._lock:
            for s in self.recent_searches:
                if (pq_norm and pq_norm in normalize_text(s)) or not pq_norm:
                    if not any(r.get("title") == s for r in results):
                        results.append({
                            "type": "history",
                            "title": s,
                            "subtitle": "Recent search"
                        })
                        if len(results) >= limit:
                            break

        return results[:limit]

    def search(self, query: str, sort: str = "relevance") -> Dict[str, Any]:
        """
        High-performance smart search:
        - Candidate pre-filtering using FTS5 prefix queries when library is large
        - Fine-grained multi-layer scoring on candidate documents
        """
        raw_q = query.strip()
        if not raw_q:
            docs = get_search_docs_data()
            synonyms_map = get_synonyms_map()
            return self.engine.search("", docs, synonyms_map, sort=sort)

        self.record_recent_search(raw_q)
        norm_tokens = normalize_text(raw_q).split()
        synonyms_map = get_synonyms_map()

        # Expand tokens with synonyms for candidate shortlisting
        expanded_candidate_tokens = list(norm_tokens)
        for t in norm_tokens:
            expanded_candidate_tokens.extend(synonyms_map.get(t, [])[:3])

        # Pre-filter candidates via FTS5 if documents exist
        status = get_search_indexing_status()
        candidate_ids = []
        if status.get("total_videos", 0) > 200:
            candidate_ids = get_candidate_video_ids_fts(expanded_candidate_tokens, limit=1000)

        if candidate_ids:
            docs = get_search_docs_data(candidate_ids)
        else:
            docs = get_search_docs_data()

        # If docs is empty because search_docs hasn't indexed yet, build on demand
        if not docs and status.get("total_videos", 0) > 0:
            self.index_all_unindexed()
            docs = get_search_docs_data()

        return self.engine.search(raw_q, docs, synonyms_map, sort=sort)

    def get_status(self) -> Dict[str, Any]:
        stat = get_search_indexing_status()
        stat["is_indexing"] = self.is_indexing
        stat["is_embedding"] = self.is_embedding
        stat["semantic_enabled"] = self.semantic_enabled and self.engine.semantic_searcher.is_ready()
        return stat
