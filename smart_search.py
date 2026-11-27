import os
import re
import math
import unicodedata
import logging
from typing import List, Dict, Any, Optional, Tuple, Set
import numpy as np
from rapidfuzz import fuzz, distance

logger = logging.getLogger("mytube.search")

# ----------------- DEVANAGARI TRANSLITERATION ----------------- #

DEVANAGARI_VOWELS = {
    'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo', 'ऋ': 'ri',
    'ए': 'e', 'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'अं': 'an', 'अः': 'ah',
    'ऑ': 'o', 'ऍ': 'e'
}

DEVANAGARI_MATRAS = {
    'ा': 'a', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo', 'ृ': 'ri',
    'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ं': 'n', 'ः': 'h',
    'ँ': 'n', 'ॅ': 'e', 'ॉ': 'o', '्': ''  # virama cancels inherent 'a'
}

DEVANAGARI_CONSONANTS = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'ng',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'ny',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v',
    'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'gh', 'ज़': 'z', 'ड़': 'd', 'ढ़': 'dh', 'फ़': 'f'
}

DEVANAGARI_DIGITS = {
    '०': '0', '१': '1', '२': '2', '३': '3', '४': '4',
    '५': '5', '६': '6', '७': '7', '८': '8', '९': '9'
}

def transliterate_devanagari(text: str) -> str:
    """
    Transliterates Devanagari Hindi text to Latin script with inherent vowel logic.
    Example: 'ज्ञान' -> 'gyan', 'हिसाब' -> 'hisab', 'कर' -> 'kar'.
    """
    if not text:
        return ""
    
    # Check if text contains Devanagari characters (\u0900-\u097F)
    if not any('\u0900' <= char <= '\u097F' for char in text):
        return text

    chars = list(text)
    out: List[str] = []
    i = 0
    n = len(chars)

    while i < n:
        c = chars[i]

        # 1. Check special ligatures
        if c == 'ज' and i + 2 < n and chars[i+1] == '्' and chars[i+2] == 'ञ':
            out.append('gyan')
            i += 3
            continue
        if c == 'क' and i + 2 < n and chars[i+1] == '्' and chars[i+2] == 'ष':
            out.append('ksh')
            i += 3
            continue
        if c == 'त' and i + 2 < n and chars[i+1] == '्' and chars[i+2] == 'र':
            out.append('tr')
            i += 3
            continue

        # 2. Check independent vowels
        if c in DEVANAGARI_VOWELS:
            out.append(DEVANAGARI_VOWELS[c])
            i += 1
            continue

        # 3. Check consonants
        if c in DEVANAGARI_CONSONANTS:
            base = DEVANAGARI_CONSONANTS[c]
            # Check next character
            if i + 1 < n:
                nxt = chars[i+1]
                if nxt == '्': # virama -> no vowel
                    out.append(base)
                    i += 2
                    continue
                elif nxt in DEVANAGARI_MATRAS:
                    out.append(base + DEVANAGARI_MATRAS[nxt])
                    i += 2
                    continue
            # Inherent vowel 'a' if not at the very end of word
            if i + 1 < n and (chars[i+1] in DEVANAGARI_CONSONANTS or chars[i+1] in DEVANAGARI_VOWELS):
                out.append(base + 'a')
            else:
                out.append(base)
            i += 1
            continue

        # 4. Standalone matras or signs
        if c in DEVANAGARI_MATRAS:
            out.append(DEVANAGARI_MATRAS[c])
            i += 1
            continue

        # 5. Digits
        if c in DEVANAGARI_DIGITS:
            out.append(DEVANAGARI_DIGITS[c])
            i += 1
            continue

        out.append(c)
        i += 1

    return "".join(out)


# ----------------- TEXT NORMALIZATION ----------------- #

SPLIT_REPLACEMENTS = [
    (r'\bind\s+as\b', 'indas'),
    (r'\be[\s-]+way\b', 'eway'),
    (r'\btally\s+prime\b', 'tallyprime'),
    (r'\bgst\s+return\b', 'gst return'),
    (r'\bincome\s+tax\s+return\b', 'itr'),
    (r'\bbalance\s+sheet\b', 'balancesheet'),
]

def normalize_text(text: str) -> str:
    """
    Standardizes text across stored documents and search queries:
    1. Transliterates Devanagari to Latin.
    2. Lowercases and strips accents/diacritics.
    3. Normalizes common splits (ind as -> indas, e-way -> eway, tally prime -> tallyprime).
    4. Strips non-alphanumeric punctuation while keeping numbers and single spaces.
    """
    if not text:
        return ""

    # Transliterate Hindi/Devanagari
    text = transliterate_devanagari(text)

    # Unicode normalization to decompose diacritics
    text = unicodedata.normalize('NFKD', text)
    text = "".join(c for c in text if not unicodedata.combining(c))

    # Lowercase
    text = text.lower()

    # Apply common phrase split joins
    for pat, rep in SPLIT_REPLACEMENTS:
        text = re.sub(pat, rep, text)

    # Replace punctuation with space, keep alphanumeric and numbers
    text = re.sub(r'[^a-z0-9\s]', ' ', text)

    # Collapse multiple whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def phonetic_code(token: str) -> str:
    """
    Generates a phonetic representation for sound-alike spellings and Hinglish variants:
    ph/f, w/v, sh/s, ee/i, oo/u, double letters, trailing a/h, gyaan/gyan/gnan, sutra/sootra.
    """
    if not token or len(token) <= 1:
        return token

    t = token.lower()

    # Pre-replacements
    t = re.sub(r'\bgn', 'gy', t)          # gnan -> gyan
    t = re.sub(r'ph', 'f', t)             # photo -> foto
    t = re.sub(r'w', 'v', t)              # vikas -> wikas
    t = re.sub(r'sh', 's', t)             # shanti -> santi
    t = re.sub(r'ee', 'i', t)             # deep -> dip
    t = re.sub(r'oo', 'u', t)             # sootra -> sutra
    t = re.sub(r'ou', 'u', t)
    t = re.sub(r'ea', 'i', t)
    t = re.sub(r'ie', 'i', t)
    t = re.sub(r'kh', 'k', t)
    t = re.sub(r'gh', 'g', t)
    t = re.sub(r'ch', 'c', t)
    t = re.sub(r'jh', 'j', t)
    t = re.sub(r'th', 't', t)
    t = re.sub(r'dh', 'd', t)
    t = re.sub(r'bh', 'b', t)
    t = re.sub(r'ck', 'k', t)
    t = re.sub(r'c(?=[aou]|\b)', 'k', t)

    # Collapse repeated consecutive characters (e.g. gyaaan -> gyan, mm -> m)
    t = re.sub(r'(.)\1+', r'\1', t)

    # Trim trailing silent vowels or aspirates
    t = re.sub(r'[ah]+$', '', t)
    return t if t else token


# ----------------- QUERY PARSING ----------------- #

class ParsedQuery:
    def __init__(self):
        self.raw_query: str = ""
        self.free_tokens: List[str] = []
        self.exact_phrases: List[str] = []
        self.excluded_words: List[str] = []
        self.filters: Dict[str, Any] = {
            "channel": None,
            "playlist": None,
            "status": None,       # "unwatched", "watched", "later"
            "min_duration": None, # in seconds
            "max_duration": None, # in seconds
            "after": None,        # YYYY-MM-DD
            "before": None        # YYYY-MM-DD
        }

def parse_duration_filter(val: str) -> Optional[int]:
    """Parses e.g. '30m', '1h', '45s', '90' into seconds."""
    m = re.match(r'^(\d+)(s|m|h)?$', val.strip().lower())
    if not m:
        return None
    num = int(m.group(1))
    unit = m.group(2) or 's'
    if unit == 'h':
        return num * 3600
    elif unit == 'm':
        return num * 60
    return num

def parse_search_query(raw_query: str) -> ParsedQuery:
    """
    Parses a search string supporting:
    - Quoted phrases: "tally prime"
    - Exclusions: -vlog
    - Inline filters: channel:name, playlist:name, unwatched, watched, later,
                      duration:>30m, duration:<10m, after:YYYY-MM-DD, before:YYYY-MM-DD
    - Free text tokens
    """
    pq = ParsedQuery()
    pq.raw_query = raw_query.strip()
    if not pq.raw_query:
        return pq

    text = pq.raw_query

    # 1. Extract exact quoted phrases: "..."
    quoted_matches = re.findall(r'"([^"]+)"', text)
    for q in quoted_matches:
        norm_q = normalize_text(q)
        if norm_q:
            pq.exact_phrases.append(norm_q)
    text = re.sub(r'"([^"]+)"', ' ', text)

    # 2. Extract tokens and inline filters
    raw_tokens = text.split()
    free_parts: List[str] = []

    for tok in raw_tokens:
        tok_clean = tok.strip()
        tok_lower = tok_clean.lower()

        # Exclusions: -word
        if tok_clean.startswith('-') and len(tok_clean) > 1:
            ex = normalize_text(tok_clean[1:])
            if ex:
                pq.excluded_words.append(ex)
            continue

        # Status filters: unwatched, watched, later
        if tok_lower == "unwatched":
            pq.filters["status"] = "unwatched"
            continue
        elif tok_lower == "watched":
            pq.filters["status"] = "watched"
            continue
        elif tok_lower == "later":
            pq.filters["status"] = "later"
            continue

        # Key-Value filters: channel:..., playlist:..., duration:>..., after:..., before:...
        if ":" in tok_clean:
            key, val = tok_clean.split(":", 1)
            key = key.lower()
            val = val.strip()

            if key == "channel":
                pq.filters["channel"] = normalize_text(val)
                continue
            elif key == "playlist":
                pq.filters["playlist"] = normalize_text(val)
                continue
            elif key == "after" and re.match(r'^\d{4}-\d{2}-\d{2}', val):
                pq.filters["after"] = val[:10]
                continue
            elif key == "before" and re.match(r'^\d{4}-\d{2}-\d{2}', val):
                pq.filters["before"] = val[:10]
                continue
            elif key == "duration":
                if val.startswith(">"):
                    sec = parse_duration_filter(val[1:])
                    if sec is not None:
                        pq.filters["min_duration"] = sec
                    continue
                elif val.startswith("<"):
                    sec = parse_duration_filter(val[1:])
                    if sec is not None:
                        pq.filters["max_duration"] = sec
                    continue

        free_parts.append(tok_clean)

    # Normalize remaining free parts
    free_text = " ".join(free_parts)
    norm_free = normalize_text(free_text)
    if norm_free:
        pq.free_tokens = norm_free.split()

    return pq


# ----------------- SEMANTIC SEARCHER (OPTIONAL) ----------------- #

class SemanticSearcher:
    """
    Optional semantic search layer using FastEmbed with paraphrase-multilingual-MiniLM-L12-v2.
    Runs locally on CPU via ONNX with zero external API calls.
    """
    def __init__(self, enabled: bool = False):
        self.enabled = enabled
        self._model = None
        self._available = False
        self._check_available()

    def _check_available(self):
        if not self.enabled:
            return
        try:
            from fastembed import TextEmbedding
            self._available = True
        except ImportError:
            self._available = False
            logger.info("FastEmbed is not installed; semantic search layer disabled.")

    def is_ready(self) -> bool:
        return self.enabled and self._available

    def get_model(self):
        if not self.is_ready():
            return None
        if self._model is None:
            try:
                from fastembed import TextEmbedding
                logger.info("Loading FastEmbed model paraphrase-multilingual-MiniLM-L12-v2...")
                self._model = TextEmbedding(model_name="paraphrase-multilingual-MiniLM-L12-v2")
            except Exception as e:
                logger.warning("Could not initialize FastEmbed model: %s", e)
                self._available = False
        return self._model

    def embed_texts(self, texts: List[str]) -> List[np.ndarray]:
        model = self.get_model()
        if not model or not texts:
            return []
        try:
            embeddings_gen = model.embed(texts)
            embeddings = [np.array(e, dtype=np.float32) for e in embeddings_gen]
            # Normalize vectors to unit length for cosine similarity via dot product
            for i in range(len(embeddings)):
                norm = np.linalg.norm(embeddings[i])
                if norm > 0:
                    embeddings[i] = embeddings[i] / norm
            return embeddings
        except Exception as e:
            logger.warning("Error computing embeddings: %s", e)
            return []

    def embed_query(self, query: str) -> Optional[np.ndarray]:
        res = self.embed_texts([query])
        return res[0] if res else None


# ----------------- SMART SEARCH ENGINE ----------------- #

class SmartSearchEngine:
    def __init__(self, min_score: float = 0.25, semantic_enabled: bool = False):
        self.min_score = min_score
        self.semantic_searcher = SemanticSearcher(enabled=semantic_enabled)

        # In-memory embedding cache: video_id -> normalized np.ndarray vector
        self._embeddings_cache: Dict[str, np.ndarray] = {}
        # Vocabulary of known words from indexed documents for "Did you mean"
        self._vocab: Set[str] = set()

    def load_embeddings_cache(self, rows: List[Dict[str, Any]]):
        """Loads cached embeddings from database search_docs table into memory."""
        cache = {}
        for r in rows:
            vid = r["video_id"]
            blob = r.get("embedding")
            if blob:
                try:
                    vec = np.frombuffer(blob, dtype=np.float32)
                    norm = np.linalg.norm(vec)
                    if norm > 0:
                        vec = vec / norm
                    cache[vid] = vec
                except Exception:
                    pass
        self._embeddings_cache = cache
        logger.info("Loaded %d video vector embeddings into memory.", len(self._embeddings_cache))

    def update_single_embedding(self, video_id: str, vec: np.ndarray):
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        self._embeddings_cache[video_id] = vec

    def build_vocabulary(self, docs: List[Dict[str, Any]]):
        """Builds in-memory vocabulary of all tokens from indexed video titles and channels."""
        vocab: Set[str] = set()
        for d in docs:
            t = d.get("title_norm", "")
            c = d.get("channel_norm", "")
            for word in t.split():
                if len(word) >= 3:
                    vocab.add(word)
            for word in c.split():
                if len(word) >= 3:
                    vocab.add(word)
        self._vocab = vocab

    def find_did_you_mean(self, token: str) -> Optional[str]:
        """
        Suggests closest correction from stored titles/channel vocabulary
        allowing 1 edit for 4-6 letters and 2 edits for 7+ letters.
        """
        if not token or len(token) < 4 or not self._vocab:
            return None
        if token in self._vocab:
            return None

        max_dist = 1 if len(token) <= 6 else 2
        best_word = None
        best_dist = 999

        for candidate in self._vocab:
            # Skip words with huge length differences
            if abs(len(candidate) - len(token)) > max_dist:
                continue
            d = distance.DamerauLevenshtein.distance(token, candidate)
            if d <= max_dist and d < best_dist:
                best_dist = d
                best_word = candidate

        return best_word

    def search(
        self,
        raw_query: str,
        docs: List[Dict[str, Any]],
        synonyms_map: Dict[str, List[str]],
        sort: str = "relevance"
    ) -> Dict[str, Any]:
        """
        Executes multi-layered smart search over normalized documents:
        1. Parse query: quoted phrases, exclusions, inline filters, tokens.
        2. Filter candidates based on inline filters and exclusions.
        3. Match layers:
           - Exact / prefix
           - Fuzzy matching (Damerau-Levenshtein / rapidfuzz)
           - Phonetic matching (Hinglish / sound-alikes)
           - Synonym expansion
           - Semantic similarity (optional via FastEmbed / NumPy)
        4. Field weighting (title=3, channel=2, playlist=2, desc=1).
        5. Did You Mean / auto-correction detection.
        6. Ranking with unwatched & recency boosts.
        """
        parsed = parse_search_query(raw_query)

        # Empty query returns unfiltered list in natural order
        if not parsed.free_tokens and not parsed.exact_phrases and not any(parsed.filters.values()):
            return {
                "results": docs,
                "total": len(docs),
                "did_you_mean": None,
                "auto_corrected": False,
                "corrected_query": None,
                "ignored_tokens": []
            }

        # Step A: Filter by inline constraints & exclusions
        filtered_docs: List[Dict[str, Any]] = []
        for d in docs:
            # Check exclusions (-word)
            if parsed.excluded_words:
                doc_text = f"{d.get('title_norm', '')} {d.get('channel_norm', '')} {d.get('desc_norm', '')}"
                if any(ex in doc_text for ex in parsed.excluded_words):
                    continue

            # Inline status filters
            if parsed.filters["status"] == "unwatched" and d.get("watched") == 1:
                continue
            elif parsed.filters["status"] == "watched" and d.get("watched") != 1:
                continue
            elif parsed.filters["status"] == "later" and d.get("in_watch_later") != 1:
                continue

            # Inline duration filters
            dur = d.get("duration_seconds", 0)
            if parsed.filters["min_duration"] and dur < parsed.filters["min_duration"]:
                continue
            if parsed.filters["max_duration"] and dur > parsed.filters["max_duration"]:
                continue

            # Inline date filters
            pub = d.get("published_at", "")[:10]
            if parsed.filters["after"] and pub < parsed.filters["after"]:
                continue
            if parsed.filters["before"] and pub > parsed.filters["before"]:
                continue

            # Inline channel / playlist name filters (fuzzy match allowed)
            if parsed.filters["channel"]:
                ch_norm = d.get("channel_norm", "")
                target_ch = parsed.filters["channel"]
                if target_ch not in ch_norm and fuzz.partial_ratio(target_ch, ch_norm) < 70:
                    continue

            if parsed.filters["playlist"]:
                pl_norm = d.get("playlists_norm", "")
                target_pl = parsed.filters["playlist"]
                if target_pl not in pl_norm and fuzz.partial_ratio(target_pl, pl_norm) < 70:
                    continue

            filtered_docs.append(d)

        # Step B: Check "Did you mean" and auto-correction
        did_you_mean_word = None
        auto_corrected = False
        corrected_query = None
        query_tokens = list(parsed.free_tokens)

        # If user typed a single word or multiple words with a typo
        corrections_map: Dict[str, str] = {}
        for t in query_tokens:
            dym = self.find_did_you_mean(t)
            if dym and dym != t:
                corrections_map[t] = dym

        # If there are corrections, record did_you_mean
        if corrections_map:
            corrected_tokens = [corrections_map.get(t, t) for t in query_tokens]
            corrected_query = " ".join(corrected_tokens)
            did_you_mean_word = corrected_query

        # Step C: Synonyms expansion
        expanded_tokens_map: Dict[str, List[str]] = {}
        for t in query_tokens:
            syns = synonyms_map.get(t, [])
            expanded_tokens_map[t] = syns

        # Also check exact phrases in synonyms (e.g. "income tax return" -> "itr")
        for phrase in parsed.exact_phrases:
            syns = synonyms_map.get(phrase, [])
            if syns:
                expanded_tokens_map[phrase] = syns

        # Step D: Optional semantic query embedding
        query_vec = None
        if self.semantic_searcher.is_ready() and (query_tokens or parsed.exact_phrases):
            query_vec = self.semantic_searcher.embed_query(raw_query)

        # Step E: Score each candidate document
        scored_results: List[Dict[str, Any]] = []
        token_hit_counts: Dict[str, int] = {t: 0 for t in query_tokens}

        for doc in filtered_docs:
            vid = doc["video_id"]
            title_norm = doc.get("title_norm", "")
            channel_norm = doc.get("channel_norm", "")
            playlists_norm = doc.get("playlists_norm", "")
            desc_norm = doc.get("desc_norm", "")

            title_tokens = set(title_norm.split())
            title_phonetics = {phonetic_code(w) for w in title_tokens}
            channel_tokens = set(channel_norm.split())

            score = 0.0
            reasons = set()
            matched_query_tokens = set()

            # 1. Quoted exact phrases check (Title weight 3.0, others 1.5)
            for phrase in parsed.exact_phrases:
                if phrase in title_norm:
                    score += 3.5
                    reasons.add("exact phrase")
                elif phrase in channel_norm or phrase in playlists_norm:
                    score += 2.0
                    reasons.add("channel" if phrase in channel_norm else "playlist")
                elif phrase in desc_norm:
                    score += 1.0
                    reasons.add("description")

            # 2. Token matching across layers
            for q_tok in query_tokens:
                q_phon = phonetic_code(q_tok)
                q_syns = expanded_tokens_map.get(q_tok, [])
                tok_matched = False
                tok_best_score = 0.0

                # --- Title Matches (Weight 3) ---
                if q_tok in title_tokens:
                    # Exact word in title
                    tok_best_score = max(tok_best_score, 3.0)
                    reasons.add("title")
                    tok_matched = True
                elif any(tt.startswith(q_tok) for tt in title_tokens if len(q_tok) >= 3):
                    # Prefix in title ("depre" -> "depreciation")
                    tok_best_score = max(tok_best_score, 2.5)
                    reasons.add("title")
                    tok_matched = True
                else:
                    # Fuzzy match in title via rapidfuzz Damerau-Levenshtein
                    max_d = 1 if len(q_tok) <= 6 else 2
                    for tt in title_tokens:
                        if abs(len(tt) - len(q_tok)) <= max_d:
                            d = distance.DamerauLevenshtein.distance(q_tok, tt)
                            if d <= max_d:
                                similarity = 1.0 - (d / max(len(q_tok), len(tt)))
                                tok_best_score = max(tok_best_score, 2.3 * similarity)
                                reasons.add("title")
                                reasons.add("spelling corrected")
                                tok_matched = True
                                break

                    # Phonetic match in title ("gyan" -> "gyaan", "sutra" -> "sootra")
                    if not tok_matched and q_phon in title_phonetics:
                        tok_best_score = max(tok_best_score, 2.1)
                        reasons.add("title")
                        reasons.add("phonetic")
                        tok_matched = True

                    # Synonyms match in title
                    if not tok_matched:
                        for syn in q_syns:
                            if syn in title_norm:
                                tok_best_score = max(tok_best_score, 2.4)
                                reasons.add("synonym")
                                tok_matched = True
                                break

                # --- Channel & Playlist Matches (Weight 2) ---
                if q_tok in channel_tokens or any(ct.startswith(q_tok) for ct in channel_tokens if len(q_tok) >= 3):
                    tok_best_score = max(tok_best_score, 2.0)
                    reasons.add("channel")
                    tok_matched = True
                elif q_tok in playlists_norm:
                    tok_best_score = max(tok_best_score, 1.8)
                    reasons.add("playlist")
                    tok_matched = True
                else:
                    for syn in q_syns:
                        if syn in channel_norm or syn in playlists_norm:
                            tok_best_score = max(tok_best_score, 1.7)
                            reasons.add("synonym")
                            tok_matched = True
                            break

                # --- Description Matches (Weight 1) ---
                if not tok_matched:
                    if q_tok in desc_norm:
                        tok_best_score = max(tok_best_score, 1.0)
                        reasons.add("description")
                        tok_matched = True
                    else:
                        for syn in q_syns:
                            if syn in desc_norm:
                                tok_best_score = max(tok_best_score, 0.9)
                                reasons.add("description")
                                tok_matched = True
                                break

                if tok_matched:
                    score += tok_best_score
                    matched_query_tokens.add(q_tok)
                    token_hit_counts[q_tok] += 1

            # 3. Multi-word coverage bonus
            if query_tokens:
                coverage = len(matched_query_tokens) / len(query_tokens)
                # Significant multiplier boost if all words match
                if coverage == 1.0:
                    score *= 1.4
                elif coverage >= 0.5:
                    score *= 1.1

            # 4. Semantic Similarity Layer
            if query_vec is not None and vid in self._embeddings_cache:
                doc_vec = self._embeddings_cache[vid]
                sim = float(np.dot(query_vec, doc_vec))
                if sim >= 0.40:
                    semantic_score = sim * 2.0
                    score += semantic_score
                    if not reasons:
                        reasons.add("similar meaning")
                    else:
                        reasons.add("similar meaning")

            # 5. Small boosts: Unwatched (+0.05) and Recency (+0.05 max)
            if doc.get("watched") != 1:
                score += 0.05
            pub_date_str = doc.get("published_at", "")[:10]
            if pub_date_str:
                try:
                    # Decay over 365 days
                    days_old = max(0, (2026 - int(pub_date_str[:4])) * 365)
                    score += max(0.0, 0.05 * (1.0 - min(days_old / 365.0, 1.0)))
                except Exception:
                    pass

            # Filter below threshold
            if score >= self.min_score and (reasons or not query_tokens):
                # Pick the primary friendly reason label
                primary_reason = "title"
                for pref in ["title", "exact phrase", "spelling corrected", "synonym", "channel", "playlist", "similar meaning", "description"]:
                    if pref in reasons:
                        primary_reason = pref
                        break

                scored_results.append({
                    "id": vid,
                    "title": doc.get("raw_title", ""),
                    "channel_title": doc.get("raw_channel", ""),
                    "thumbnail": doc.get("thumbnail", ""),
                    "published_at": doc.get("published_at", ""),
                    "duration_seconds": doc.get("duration_seconds", 0),
                    "embeddable": doc.get("embeddable", 1),
                    "live_status": doc.get("live_status", "none"),
                    "is_short": doc.get("is_short", 0),
                    "watched": doc.get("watched", 0),
                    "progress_seconds": doc.get("progress_seconds", 0),
                    "in_watch_later": doc.get("in_watch_later", 0),
                    "score": round(score, 3),
                    "match_reason": primary_reason,
                    "match_reasons": [primary_reason] if primary_reason else [],
                    "matched_tokens": list(matched_query_tokens),
                    "highlight_tokens": list(matched_query_tokens)
                })

        # Step F: Identify ignored tokens (tokens that matched 0 documents)
        ignored_tokens: List[str] = []
        if len(query_tokens) > 1:
            for t, cnt in token_hit_counts.items():
                if cnt == 0:
                    ignored_tokens.append(t)

        # Step G: Auto-correction decision
        # If original query had very few or zero hits, but a high-confidence correction exists,
        # automatically re-search using the corrected query and flag auto_corrected=True
        if len(scored_results) == 0 and corrected_query and corrected_query != raw_query:
            auto_res = self.search(corrected_query, docs, synonyms_map, sort=sort)
            if auto_res["results"]:
                return {
                    "results": auto_res["results"],
                    "total": auto_res["total"],
                    "did_you_mean": None,
                    "auto_corrected": True,
                    "corrected_query": corrected_query,
                    "original_query": raw_query,
                    "ignored_tokens": ignored_tokens
                }

        # Step H: Sorting
        if sort == "newest":
            scored_results.sort(key=lambda x: x.get("published_at", ""), reverse=True)
        elif sort == "oldest":
            scored_results.sort(key=lambda x: x.get("published_at", ""))
        elif sort == "longest":
            scored_results.sort(key=lambda x: x.get("duration_seconds", 0), reverse=True)
        else: # "relevance" / best match
            scored_results.sort(key=lambda x: x["score"], reverse=True)

        return {
            "results": scored_results,
            "total": len(scored_results),
            "did_you_mean": did_you_mean_word,
            "auto_corrected": auto_corrected,
            "corrected_query": corrected_query,
            "ignored_tokens": ignored_tokens
        }
