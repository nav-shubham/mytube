// App State
const state = {
  channelId: null,
  channelTitle: null,
  playlistId: null,
  playlistTitle: null,
  playlistSort: "playlist",
  groupName: null,
  source: "all",
  watchLaterOnly: false,
  savedOnly: false,
  unwatchedOnly: false,
  includeShorts: false,
  dateRange: "all",
  searchQuery: "",
  searchSort: "relevance",
  page: 1,
  limit: 24,
  isLoading: false,
  hasMore: false,
  channels: [],
  playlists: [],
  savedSearches: []
};

// DOM Elements
const videoGrid = document.getElementById("videoGrid");
const loadMoreContainer = document.getElementById("loadMoreContainer");
const loadMoreBtn = document.getElementById("loadMoreBtn");
const unwatchedToggle = document.getElementById("unwatchedToggle");
const shortsToggle = document.getElementById("shortsToggle");
const dateRangeFilters = document.getElementById("dateRangeFilters");
const sourceFilters = document.getElementById("sourceFilters");
const playlistSortControls = document.getElementById("playlistSortControls");
const sortPlaylistOrderBtn = document.getElementById("sortPlaylistOrderBtn");
const sortNewestBtn = document.getElementById("sortNewestBtn");
const channelGroupsContainer = document.getElementById("channelGroupsContainer");
const playlistsGroupsContainer = document.getElementById("playlistsGroupsContainer");
const navAllVideos = document.getElementById("navAllVideos");
const navSavedVideos = document.getElementById("navSavedVideos");
const savedVideosBadge = document.getElementById("savedVideosBadge");
const navWatchLater = document.getElementById("navWatchLater");
const watchLaterBadge = document.getElementById("watchLaterBadge");
const activeFilterHeading = document.getElementById("activeFilterHeading");
const activeFilterTitle = document.getElementById("activeFilterTitle");
const clearFilterBtn = document.getElementById("clearFilterBtn");
const globalSearchInput = document.getElementById("globalSearchInput");
const globalSearchForm = document.getElementById("globalSearchForm");
const syncStatusText = document.getElementById("syncStatusText");

// Smart Search & Suggestions DOM Elements
const searchSuggestionsBox = document.getElementById("searchSuggestionsBox");
const savedSearchesHeader = document.getElementById("savedSearchesHeader");
const savedSearchesToggleIcon = document.getElementById("savedSearchesToggleIcon");
const savedSearchesContainer = document.getElementById("savedSearchesContainer");
const searchMetaBanner = document.getElementById("searchMetaBanner");
const searchResultCountText = document.getElementById("searchResultCountText");
const saveCurrentSearchBtn = document.getElementById("saveCurrentSearchBtn");
const searchSortSelect = document.getElementById("searchSortSelect");
const autoCorrectedNotice = document.getElementById("autoCorrectedNotice");
const autoCorrectedTerm = document.getElementById("autoCorrectedTerm");
const searchOriginalLink = document.getElementById("searchOriginalLink");
const didYouMeanNotice = document.getElementById("didYouMeanNotice");
const didYouMeanLink = document.getElementById("didYouMeanLink");
const ignoredTokensNotice = document.getElementById("ignoredTokensNotice");
const ignoredTokensList = document.getElementById("ignoredTokensList");
const indexInProgressNotice = document.getElementById("indexInProgressNotice");

// Initialize from URL search params
function initFromUrl() {
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.has("q")) {
    state.searchQuery = urlParams.get("q");
    if (globalSearchInput) globalSearchInput.value = state.searchQuery;
  }
  if (urlParams.has("channel")) {
    state.channelId = urlParams.get("channel");
    state.source = "channels";
  }
  if (urlParams.has("playlist") || urlParams.has("list")) {
    state.playlistId = urlParams.get("playlist") || urlParams.get("list");
    state.source = "playlists";
  }
  if (urlParams.has("source")) {
    state.source = urlParams.get("source").toLowerCase();
  }
  if (urlParams.has("saved")) {
    state.savedOnly = urlParams.get("saved") === "1" || urlParams.get("saved") === "true";
    if (state.savedOnly) state.source = "saved";
  }
  if (urlParams.has("sort")) {
    state.playlistSort = urlParams.get("sort");
    state.searchSort = urlParams.get("sort");
    if (searchSortSelect) searchSortSelect.value = state.searchSort;
  }
  if (urlParams.has("group")) {
    state.groupName = urlParams.get("group");
  }
  if (urlParams.has("watch_later")) {
    state.watchLaterOnly = urlParams.get("watch_later") === "1" || urlParams.get("watch_later") === "true";
  }
  if (urlParams.has("unwatched")) {
    state.unwatchedOnly = urlParams.get("unwatched") === "1";
    unwatchedToggle.checked = state.unwatchedOnly;
  }
  if (urlParams.has("shorts")) {
    state.includeShorts = urlParams.get("shorts") === "1";
    shortsToggle.checked = state.includeShorts;
  }
  if (urlParams.has("range")) {
    state.dateRange = urlParams.get("range");
    updateDateRangeUI(state.dateRange);
  }

  updateSourceUI(state.source);
}

// Helpers
function formatDuration(seconds) {
  if (!seconds || seconds <= 0) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) {
    return `${h}:${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
  }
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function formatRelativeTime(dateString) {
  if (!dateString) return "";
  const date = new Date(dateString);
  const now = new Date();
  const diffSec = Math.floor((now - date) / 1000);

  if (diffSec < 60) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 7) return `${diffDays}d ago`;
  const diffWeeks = Math.floor(diffDays / 7);
  if (diffWeeks < 4) return `${diffWeeks}w ago`;
  const diffMonths = Math.floor(diffDays / 30);
  if (diffMonths < 12) return `${diffMonths}mo ago`;
  const diffYears = Math.floor(diffDays / 365);
  return `${diffYears}y ago`;
}

function escapeHtml(str) {
  if (!str) return "";
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function highlightTokensInTitle(rawTitle, tokens) {
  if (!rawTitle) return "";
  if (!tokens || !tokens.length) return escapeHtml(rawTitle);

  const cleanTokens = tokens
    .map(t => (t || "").trim())
    .filter(t => t.length >= 2);

  if (!cleanTokens.length) return escapeHtml(rawTitle);

  // Build a regex matching any of the tokens (escape special regex chars)
  const escaped = cleanTokens.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(${escaped.join("|")})`, "gi");

  const parts = rawTitle.split(regex);
  return parts.map(part => {
    if (!part) return "";
    const isMatch = cleanTokens.some(t => t.toLowerCase() === part.toLowerCase());
    if (isMatch) {
      return `<mark>${escapeHtml(part)}</mark>`;
    }
    return escapeHtml(part);
  }).join("");
}

function renderMatchReasonBadges(reasons) {
  if (!reasons || !reasons.length) return "";
  const reasonMap = {
    "title": { label: "Title Match", cls: "reason-title" },
    "channel": { label: "Channel Match", cls: "reason-channel" },
    "playlist": { label: "Playlist Match", cls: "reason-playlist" },
    "description": { label: "Description Match", cls: "reason-description" },
    "similar meaning": { label: "Similar Meaning", cls: "reason-similar-meaning" },
    "spelling corrected": { label: "Spelling Corrected", cls: "reason-spelling-corrected" }
  };
  return reasons.slice(0, 2).map(r => {
    const key = (r || "").toLowerCase();
    const info = reasonMap[key] || { label: r, cls: "reason-title" };
    return `<span class="badge-reason ${info.cls}">${escapeHtml(info.label)}</span>`;
  }).join(" ");
}

// Header and Active Filter Display
function updateActiveFilterUI() {
  let title = "";
  if (state.watchLaterOnly) {
    title = "Watch Later";
  } else if (state.source === "saved" || state.savedOnly) {
    title = "Saved Videos";
  } else if (state.playlistTitle) {
    title = `Playlist: ${state.playlistTitle}`;
  } else if (state.playlistId) {
    const pl = state.playlists.find(p => p.id === state.playlistId);
    title = `Playlist: ${pl ? pl.title : state.playlistId}`;
  } else if (state.channelTitle) {
    title = `Channel: ${state.channelTitle}`;
  } else if (state.channelId) {
    const ch = state.channels.find(c => c.id === state.channelId);
    title = `Channel: ${ch ? ch.title : state.channelId}`;
  } else if (state.groupName) {
    title = `Group: ${state.groupName}`;
  } else if (state.searchQuery) {
    title = `Search: "${state.searchQuery}"`;
  } else if (state.source && state.source !== "all") {
    title = `Source: ${state.source.charAt(0).toUpperCase() + state.source.slice(1)}`;
  }

  if (title) {
    activeFilterTitle.textContent = title;
    activeFilterHeading.style.display = "block";
  } else {
    activeFilterHeading.style.display = "none";
  }

  // Show/Hide playlist sorting controls
  if (state.playlistId) {
    playlistSortControls.style.display = "flex";
    if (state.playlistSort === "newest") {
      sortNewestBtn.classList.add("active");
      sortPlaylistOrderBtn.classList.remove("active");
    } else {
      sortPlaylistOrderBtn.classList.add("active");
      sortNewestBtn.classList.remove("active");
    }
  } else {
    playlistSortControls.style.display = "none";
  }

  // Update active sidebar selection
  document.querySelectorAll(".nav-item").forEach(item => item.classList.remove("active"));
  if (state.watchLaterOnly) {
    navWatchLater.classList.add("active");
  } else if (state.source === "saved" || state.savedOnly) {
    navSavedVideos.classList.add("active");
  } else if (state.playlistId) {
    const el = document.getElementById(`nav-pl-${state.playlistId}`);
    if (el) el.classList.add("active");
  } else if (state.channelId) {
    const el = document.getElementById(`nav-ch-${state.channelId}`);
    if (el) el.classList.add("active");
  } else if (!state.groupName && !state.searchQuery && state.source === "all") {
    navAllVideos.classList.add("active");
  }
}

function updateDateRangeUI(range) {
  dateRangeFilters.querySelectorAll(".chip-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.range === range);
  });
}

function updateSourceUI(source) {
  sourceFilters.querySelectorAll(".chip-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.source === source);
  });
}

// Fetch Playlists for Sidebar
async function loadPlaylists() {
  try {
    const res = await fetch("/api/playlists");
    if (!res.ok) return;
    const data = await res.json();
    state.playlists = data.playlists || [];

    const groups = {};
    state.playlists.forEach(pl => {
      const g = pl.group_name || "Playlists";
      if (!groups[g]) groups[g] = [];
      groups[g].push(pl);
    });

    renderPlaylistsSidebar(groups);
    updateActiveFilterUI();
  } catch (err) {
    console.error("Failed to load playlists:", err);
  }
}

function renderPlaylistsSidebar(groups) {
  playlistsGroupsContainer.innerHTML = "";
  const sortedGroups = Object.keys(groups).sort();

  sortedGroups.forEach(grpName => {
    const plList = groups[grpName];
    const section = document.createElement("div");
    section.className = "nav-section";

    plList.forEach(pl => {
      const plItem = document.createElement("div");
      plItem.className = "nav-item";
      plItem.id = `nav-pl-${pl.id}`;

      const avatarHtml = pl.thumbnail 
        ? `<img class="channel-avatar" style="border-radius:4px;" src="${escapeHtml(pl.thumbnail)}" alt="" loading="lazy">`
        : `<div class="channel-avatar" style="border-radius:4px; background:#444;"></div>`;

      plItem.innerHTML = `
        ${avatarHtml}
        <span class="nav-item-title" title="${escapeHtml(pl.title)}">${escapeHtml(pl.title)}</span>
        ${pl.unwatched_count > 0 ? `<span class="nav-badge">${pl.unwatched_count}</span>` : ""}
      `;

      plItem.addEventListener("click", () => {
        state.playlistId = pl.id;
        state.playlistTitle = pl.title;
        state.channelId = null;
        state.channelTitle = null;
        state.groupName = null;
        state.source = "playlists";
        state.savedOnly = false;
        state.watchLaterOnly = false;
        state.page = 1;
        updateSourceUI("playlists");
        updateActiveFilterUI();
        fetchVideos(true);
      });

      section.appendChild(plItem);
    });

    playlistsGroupsContainer.appendChild(section);
  });
}

// Fetch Channels for Sidebar
async function loadChannels() {
  try {
    const res = await fetch("/api/channels");
    if (!res.ok) return;
    const data = await res.json();
    state.channels = data.channels || [];

    const groups = {};
    state.channels.forEach(ch => {
      const g = ch.group_name || "General";
      if (!groups[g]) groups[g] = [];
      groups[g].push(ch);
    });

    renderChannelSidebar(groups);
    updateActiveFilterUI();
  } catch (err) {
    console.error("Failed to load channels:", err);
  }
}

function renderChannelSidebar(groups) {
  channelGroupsContainer.innerHTML = "";
  const sortedGroups = Object.keys(groups).sort();

  sortedGroups.forEach(grpName => {
    const chList = groups[grpName];
    const section = document.createElement("div");
    section.className = "nav-section";

    const titleEl = document.createElement("div");
    titleEl.className = "nav-section-title";
    titleEl.id = `nav-grp-${grpName}`;
    titleEl.innerHTML = `<span>${escapeHtml(grpName)}</span> <span style="font-size: 0.7rem; opacity: 0.7;">(${chList.length})</span>`;
    titleEl.addEventListener("click", () => {
      state.groupName = grpName;
      state.channelId = null;
      state.channelTitle = null;
      state.playlistId = null;
      state.playlistTitle = null;
      state.source = "channels";
      state.savedOnly = false;
      state.watchLaterOnly = false;
      state.page = 1;
      updateActiveFilterUI();
      fetchVideos(true);
    });
    section.appendChild(titleEl);

    chList.forEach(ch => {
      const chItem = document.createElement("div");
      chItem.className = "nav-item";
      chItem.id = `nav-ch-${ch.id}`;
      
      const avatarHtml = ch.thumbnail 
        ? `<img class="channel-avatar" src="${escapeHtml(ch.thumbnail)}" alt="" loading="lazy">`
        : `<div class="channel-avatar" style="background:#555;"></div>`;

      chItem.innerHTML = `
        ${avatarHtml}
        <span class="nav-item-title" title="${escapeHtml(ch.title)}">${escapeHtml(ch.title)}</span>
        ${ch.unwatched_count > 0 ? `<span class="nav-badge">${ch.unwatched_count}</span>` : ""}
      `;

      chItem.addEventListener("click", () => {
        state.channelId = ch.id;
        state.channelTitle = ch.title;
        state.playlistId = null;
        state.playlistTitle = null;
        state.groupName = null;
        state.source = "channels";
        state.savedOnly = false;
        state.watchLaterOnly = false;
        state.page = 1;
        updateSourceUI("channels");
        updateActiveFilterUI();
        fetchVideos(true);
      });

      section.appendChild(chItem);
    });

    channelGroupsContainer.appendChild(section);
  });
}

// Fetch saved videos count for sidebar badge
async function loadSavedVideosCount() {
  try {
    const res = await fetch("/api/saved-videos");
    if (res.ok) {
      const data = await res.json();
      const count = (data.saved_videos || []).length;
      if (count > 0) {
        savedVideosBadge.textContent = count;
        savedVideosBadge.style.display = "inline-block";
      } else {
        savedVideosBadge.style.display = "none";
      }
    }
  } catch (e) {}
}

// Fetch Videos
async function fetchVideos(reset = false) {
  if (state.isLoading) return;
  state.isLoading = true;

  const isSmartSearch = Boolean(state.searchQuery && state.searchQuery.trim());

  if (reset) {
    state.page = 1;
    videoGrid.innerHTML = `
      <div class="empty-state">
        <div class="spinning" style="display:inline-block; font-size: 2rem;">&#8635;</div>
        <p style="margin-top: 10px;">${isSmartSearch ? "Searching library..." : "Loading videos..."}</p>
      </div>
    `;
    loadMoreContainer.style.display = "none";
  } else {
    loadMoreBtn.textContent = "Loading...";
  }

  if (isSmartSearch) {
    if (searchMetaBanner) searchMetaBanner.style.display = "block";
  } else {
    if (searchMetaBanner) searchMetaBanner.style.display = "none";
  }

  let apiUrl = "";
  if (isSmartSearch) {
    const searchParams = new URLSearchParams({
      q: state.searchQuery.trim(),
      sort: state.searchSort || "relevance",
      page: state.page,
      limit: state.limit
    });
    apiUrl = `/api/search?${searchParams.toString()}`;
  } else {
    const params = new URLSearchParams({
      page: state.page,
      limit: state.limit,
      shorts: state.includeShorts ? "1" : "0",
      unwatched: state.unwatchedOnly ? "1" : "0",
      range: state.dateRange
    });

    if (state.source) params.append("source", state.source);
    if (state.channelId) params.append("channel", state.channelId);
    if (state.playlistId) {
      params.append("playlist", state.playlistId);
      if (state.playlistSort) params.append("sort", state.playlistSort);
    }
    if (state.groupName) params.append("group", state.groupName);
    if (state.savedOnly || state.source === "saved") params.append("saved", "1");
    if (state.watchLaterOnly) params.append("watch_later", "1");
    apiUrl = `/api/videos?${params.toString()}`;
  }

  try {
    const res = await fetch(apiUrl);
    if (!res.ok) throw new Error("Failed to load videos");
    const data = await res.json();

    if (reset) {
      videoGrid.innerHTML = "";
    }

    const videos = isSmartSearch ? (data.results || []) : (data.videos || []);
    state.hasMore = Boolean(data.has_more);

    if (state.watchLaterOnly && !isSmartSearch) {
      watchLaterBadge.textContent = data.total || 0;
      watchLaterBadge.style.display = (data.total > 0) ? "inline-block" : "none";
    }

    if (isSmartSearch) {
      // Update result count header
      if (searchResultCountText) {
        const totalCount = data.total || 0;
        searchResultCountText.textContent = `${totalCount.toLocaleString()} result${totalCount === 1 ? "" : "s"} for "${state.searchQuery}"`;
      }

      // Auto-corrected banner
      if (autoCorrectedNotice) {
        if (data.auto_corrected && data.corrected_query) {
          autoCorrectedNotice.style.display = "block";
          if (autoCorrectedTerm) autoCorrectedTerm.textContent = data.corrected_query;
          if (searchOriginalLink) {
            searchOriginalLink.textContent = data.original_query;
            searchOriginalLink.onclick = (e) => {
              e.preventDefault();
              state.searchQuery = `"${data.original_query}"`;
              if (globalSearchInput) globalSearchInput.value = state.searchQuery;
              fetchVideos(true);
            };
          }
        } else {
          autoCorrectedNotice.style.display = "none";
        }
      }

      // Did You Mean banner
      if (didYouMeanNotice) {
        if (data.did_you_mean && !data.auto_corrected) {
          didYouMeanNotice.style.display = "block";
          if (didYouMeanLink) {
            didYouMeanLink.textContent = data.did_you_mean;
            didYouMeanLink.onclick = (e) => {
              e.preventDefault();
              state.searchQuery = data.did_you_mean;
              if (globalSearchInput) globalSearchInput.value = state.searchQuery;
              fetchVideos(true);
            };
          }
        } else {
          didYouMeanNotice.style.display = "none";
        }
      }

      // Ignored Tokens banner
      if (ignoredTokensNotice) {
        if (data.ignored_tokens && data.ignored_tokens.length > 0) {
          ignoredTokensNotice.style.display = "block";
          if (ignoredTokensList) {
            ignoredTokensList.textContent = data.ignored_tokens.map(t => `'${t}'`).join(", ");
          }
        } else {
          ignoredTokensNotice.style.display = "none";
        }
      }

      // Index in progress banner
      if (indexInProgressNotice) {
        indexInProgressNotice.style.display = data.indexing_in_progress ? "block" : "none";
      }
    }

    if (videos.length === 0 && reset) {
      if (isSmartSearch) {
        videoGrid.innerHTML = `
          <div class="empty-state">
            <svg viewBox="0 0 24 24"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>
            <h3>No matching videos found</h3>
            <p style="margin-top: 6px;">Try adjusting your spelling or using fewer keywords. Smart search checks titles, channels, playlists, and descriptions.</p>
          </div>
        `;
      } else if (state.channels.length === 0 && state.playlists.length === 0) {
        videoGrid.innerHTML = `
          <div class="empty-state">
            <svg viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z"/></svg>
            <h3>No channels or playlists added yet</h3>
            <p style="margin: 8px 0 16px;">Add your favorite channels, playlists, or save single videos to build your personal feed.</p>
            <a href="/channels" class="btn-pill btn-primary">+ Add Content</a>
          </div>
        `;
      } else {
        videoGrid.innerHTML = `
          <div class="empty-state">
            <svg viewBox="0 0 24 24"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>
            <h3>No videos found</h3>
            <p>Try switching source filters, date ranges, or turning off unwatched-only.</p>
          </div>
        `;
      }
    } else {
      renderVideos(videos);
    }

    if (state.hasMore) {
      loadMoreContainer.style.display = "flex";
      loadMoreBtn.textContent = "Load more videos";
    } else {
      loadMoreContainer.style.display = "none";
    }

  } catch (err) {
    console.error("Error loading videos:", err);
    if (reset) {
      videoGrid.innerHTML = `
        <div class="empty-state">
          <p>Error loading videos: ${err.message}</p>
          <button class="btn-pill" onclick="fetchVideos(true)" style="margin-top: 10px;">Retry</button>
        </div>
      `;
    }
  } finally {
    state.isLoading = false;
  }
}

// Render video cards
function renderVideos(videos) {
  const fragment = document.createDocumentFragment();

  videos.forEach(v => {
    const card = document.createElement("div");
    card.className = `video-card ${v.watched ? "watched" : ""}`;
    card.id = `video-card-${v.id}`;

    // Progress bar calculations
    let progressHtml = "";
    if (v.duration_seconds > 0 && v.progress_seconds > 0 && !v.watched) {
      const pct = Math.min(100, Math.round((v.progress_seconds / v.duration_seconds) * 100));
      progressHtml = `
        <div class="progress-bar-container">
          <div class="progress-bar-fill" style="width: ${pct}%"></div>
        </div>
      `;
    }

    // Badge duration / live / short
    let badgeHtml = "";
    if (v.live_status === "live") {
      badgeHtml = `<div class="duration-badge live-badge">LIVE</div>`;
    } else if (v.live_status === "upcoming") {
      badgeHtml = `<div class="duration-badge live-badge" style="background:#555;">UPCOMING</div>`;
    } else if (v.duration_seconds > 0) {
      badgeHtml = `<div class="duration-badge">${formatDuration(v.duration_seconds)}</div>`;
    }

    const shortBadgeHtml = v.is_short ? `
      <div class="short-badge">
        <svg viewBox="0 0 24 24"><path d="M17.77 10.32l-1.2-.5L18 9.06c1.84-.96 2.53-3.23 1.56-5.06s-3.24-2.53-5.07-1.56L6 6.94c-1.29.68-2.07 2.04-2 3.49.07 1.42.93 2.67 2.22 3.25.03.01 1.2.5 1.2.5L6 14.94c-1.84.96-2.53 3.23-1.56 5.06s3.24 2.53 5.07 1.56l8.5-4.5c1.29-.68 2.06-2.04 1.99-3.49-.07-1.42-.94-2.68-2.23-3.25zM10 14.5v-5l4.5 2.5-4.5 2.5z"/></svg>
        Short
      </div>
    ` : "";

    const savedBadgeHtml = v.is_saved ? `
      <div class="short-badge" style="top: 8px; right: 8px; left: auto; background: rgba(30, 80, 160, 0.85);">
        Saved
      </div>
    ` : "";

    const channelAvatar = v.channel_thumbnail 
      ? `<img class="channel-avatar-sm" src="${escapeHtml(v.channel_thumbnail)}" alt="" loading="lazy">` 
      : `<div class="channel-avatar-sm" style="display:flex;align-items:center;justify-content:center;font-weight:bold;color:#aaa;">${(v.channel_title||"")[0]||"Y"}</div>`;

    // Watch URL (include playlist context if currently browsing a playlist)
    const watchUrl = state.playlistId ? `/watch/${v.id}?playlist=${encodeURIComponent(state.playlistId)}` : `/watch/${v.id}`;

    // Highlighted Title and Match Reason Badges
    const titleHtml = highlightTokensInTitle(v.title, v.highlight_tokens);
    const reasonBadgesHtml = renderMatchReasonBadges(v.match_reasons);

    card.innerHTML = `
      <div class="thumbnail-wrapper">
        <a href="${watchUrl}">
          <img class="video-thumbnail" src="${escapeHtml(v.thumbnail || '/static/placeholder.svg')}" alt="${escapeHtml(v.title)}" loading="lazy">
        </a>
        ${badgeHtml}
        ${shortBadgeHtml}
        ${savedBadgeHtml}
        ${progressHtml}

        <div class="card-quick-actions">
          <button class="btn-card-action ${v.in_watch_later ? 'active' : ''}" data-action="watch-later" data-id="${v.id}" title="${v.in_watch_later ? 'Remove from Watch Later' : 'Watch Later'}">
            <svg viewBox="0 0 24 24"><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10 10-4.5 10-10S17.5 2 12 2zm4.2 14.2L11 13V7h1.5v5.2l4.5 2.7-.8 1.3z"/></svg>
          </button>
          <button class="btn-card-action ${v.watched ? 'active' : ''}" data-action="toggle-watched" data-id="${v.id}" title="${v.watched ? 'Mark unwatched' : 'Mark watched'}">
            <svg viewBox="0 0 24 24"><path d="M9 16.2L4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4L9 16.2z"/></svg>
          </button>
        </div>
      </div>

      <div class="video-details">
        <a href="#" class="channel-link-filter" data-channel-id="${v.channel_id}" data-channel-title="${escapeHtml(v.channel_title)}" title="${escapeHtml(v.channel_title)}">
          ${channelAvatar}
        </a>
        <div class="video-meta">
          ${reasonBadgesHtml ? `<div style="margin-bottom: 2px;">${reasonBadgesHtml}</div>` : ""}
          <a href="${watchUrl}">
            <h3 class="video-title" title="${escapeHtml(v.title)}">${titleHtml}</h3>
          </a>
          <a href="#" class="video-channel channel-link-filter" data-channel-id="${v.channel_id}" data-channel-title="${escapeHtml(v.channel_title)}">
            ${escapeHtml(v.channel_title)}
          </a>
          <div class="video-extra">
            <span>${formatRelativeTime(v.published_at)}</span>
            ${v.watched ? '<span class="watched-indicator">&#10003; Watched</span>' : ''}
          </div>
        </div>
      </div>
    `;

    fragment.appendChild(card);
  });

  videoGrid.appendChild(fragment);
  bindCardActions();
}

// Bind quick actions on video cards
function bindCardActions() {
  document.querySelectorAll("[data-action='watch-later']").forEach(btn => {
    btn.onclick = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const vid = btn.dataset.id;
      const isAdded = btn.classList.contains("active");
      try {
        const method = isAdded ? "DELETE" : "POST";
        const res = await fetch(`/api/watch-later/${vid}`, { method });
        if (res.ok) {
          btn.classList.toggle("active");
          btn.title = btn.classList.contains("active") ? "Remove from Watch Later" : "Watch Later";
          if (state.watchLaterOnly && isAdded) {
            const card = document.getElementById(`video-card-${vid}`);
            if (card) card.remove();
          }
        }
      } catch (err) {
        console.error("Watch later update failed:", err);
      }
    };
  });

  document.querySelectorAll("[data-action='toggle-watched']").forEach(btn => {
    btn.onclick = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const vid = btn.dataset.id;
      const card = document.getElementById(`video-card-${vid}`);
      const isWatched = card.classList.contains("watched");
      try {
        const res = await fetch(`/api/watch/${vid}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ watched: !isWatched })
        });
        if (res.ok) {
          card.classList.toggle("watched");
          btn.classList.toggle("active");
          btn.title = !isWatched ? "Mark unwatched" : "Mark watched";
          if (state.unwatchedOnly && !isWatched) {
            card.remove();
          }
        }
      } catch (err) {
        console.error("Watched state update failed:", err);
      }
    };
  });

  document.querySelectorAll(".channel-link-filter").forEach(link => {
    link.onclick = (e) => {
      e.preventDefault();
      state.channelId = link.dataset.channelId;
      state.channelTitle = link.dataset.channelTitle;
      state.playlistId = null;
      state.playlistTitle = null;
      state.groupName = null;
      state.source = "channels";
      state.watchLaterOnly = false;
      state.savedOnly = false;
      state.page = 1;
      updateSourceUI("channels");
      updateActiveFilterUI();
      fetchVideos(true);
    };
  });
}

// Event Listeners
navAllVideos.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.playlistId = null;
  state.playlistTitle = null;
  state.groupName = null;
  state.source = "all";
  state.watchLaterOnly = false;
  state.savedOnly = false;
  state.searchQuery = "";
  if (globalSearchInput) globalSearchInput.value = "";
  updateSourceUI("all");
  updateActiveFilterUI();
  fetchVideos(true);
});

navSavedVideos.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.playlistId = null;
  state.playlistTitle = null;
  state.groupName = null;
  state.source = "saved";
  state.savedOnly = true;
  state.watchLaterOnly = false;
  updateSourceUI("saved");
  updateActiveFilterUI();
  fetchVideos(true);
});

navWatchLater.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.playlistId = null;
  state.playlistTitle = null;
  state.groupName = null;
  state.watchLaterOnly = true;
  state.savedOnly = false;
  updateActiveFilterUI();
  fetchVideos(true);
});

sourceFilters.addEventListener("click", (e) => {
  const btn = e.target.closest(".chip-btn");
  if (!btn) return;
  state.source = btn.dataset.source;
  state.channelId = null;
  state.channelTitle = null;
  state.playlistId = null;
  state.playlistTitle = null;
  state.groupName = null;
  state.savedOnly = state.source === "saved";
  state.watchLaterOnly = false;
  updateSourceUI(state.source);
  updateActiveFilterUI();
  fetchVideos(true);
});

sortPlaylistOrderBtn.addEventListener("click", () => {
  state.playlistSort = "playlist";
  updateActiveFilterUI();
  fetchVideos(true);
});

sortNewestBtn.addEventListener("click", () => {
  state.playlistSort = "newest";
  updateActiveFilterUI();
  fetchVideos(true);
});

clearFilterBtn.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.playlistId = null;
  state.playlistTitle = null;
  state.groupName = null;
  state.source = "all";
  state.watchLaterOnly = false;
  state.savedOnly = false;
  state.searchQuery = "";
  if (globalSearchInput) globalSearchInput.value = "";
  updateSourceUI("all");
  updateActiveFilterUI();
  fetchVideos(true);
});

unwatchedToggle.addEventListener("change", (e) => {
  state.unwatchedOnly = e.target.checked;
  fetchVideos(true);
});

shortsToggle.addEventListener("change", (e) => {
  state.includeShorts = e.target.checked;
  fetchVideos(true);
});

dateRangeFilters.addEventListener("click", (e) => {
  const btn = e.target.closest(".chip-btn");
  if (!btn) return;
  state.dateRange = btn.dataset.range;
  updateDateRangeUI(state.dateRange);
  fetchVideos(true);
});

loadMoreBtn.addEventListener("click", () => {
  if (state.hasMore && !state.isLoading) {
    state.page += 1;
    fetchVideos(false);
  }
});

// Search input handling
if (globalSearchForm) {
  globalSearchForm.addEventListener("submit", (e) => {
    e.preventDefault();
    hideSuggestions();
    state.searchQuery = globalSearchInput.value.trim();
    state.page = 1;
    updateActiveFilterUI();
    fetchVideos(true);
  });
}

// Search Sort Change Handler
if (searchSortSelect) {
  searchSortSelect.addEventListener("change", (e) => {
    state.searchSort = e.target.value;
    fetchVideos(true);
  });
}

// Save Current Search Button
if (saveCurrentSearchBtn) {
  saveCurrentSearchBtn.addEventListener("click", async () => {
    if (!state.searchQuery) return;
    const name = prompt("Name for this saved search / smart list:", state.searchQuery);
    if (!name || !name.trim()) return;
    try {
      const res = await fetch("/api/saved-searches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), query: state.searchQuery.trim() })
      });
      if (res.ok) {
        loadSavedSearches();
      } else {
        const err = await res.json();
        alert(err.error || "Failed to save search");
      }
    } catch (e) {
      alert("Error saving search: " + e.message);
    }
  });
}

// Load and Render Saved Searches (Smart Lists)
async function loadSavedSearches() {
  if (!savedSearchesContainer) return;
  try {
    const res = await fetch("/api/saved-searches");
    if (!res.ok) return;
    const data = await res.json();
    const list = data.saved_searches || [];
    state.savedSearches = list;

    if (list.length === 0) {
      if (savedSearchesHeader) savedSearchesHeader.style.display = "none";
      savedSearchesContainer.innerHTML = "";
      return;
    }

    if (savedSearchesHeader) savedSearchesHeader.style.display = "flex";
    savedSearchesContainer.innerHTML = list.map(s => `
      <div class="saved-search-item ${state.searchQuery === s.query ? 'active' : ''}" data-query="${escapeHtml(s.query)}">
        <span class="saved-search-label">
          <svg style="width:14px;height:14px;fill:currentColor;flex-shrink:0;" viewBox="0 0 24 24"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>
          <span>${escapeHtml(s.name || s.query)}</span>
        </span>
        <button class="saved-search-delete" data-id="${s.id}" title="Remove saved search">&times;</button>
      </div>
    `).join("");

  } catch (e) {
    console.error("Failed to load saved searches:", e);
  }
}

if (savedSearchesContainer) {
  savedSearchesContainer.addEventListener("click", async (e) => {
    const delBtn = e.target.closest(".saved-search-delete");
    if (delBtn) {
      e.stopPropagation();
      const id = delBtn.dataset.id;
      if (!confirm("Delete this saved search?")) return;
      try {
        const res = await fetch(`/api/saved-searches/${id}`, { method: "DELETE" });
        if (res.ok) {
          loadSavedSearches();
        }
      } catch (err) {
        console.error("Delete saved search error:", err);
      }
      return;
    }

    const item = e.target.closest(".saved-search-item");
    if (item) {
      state.searchQuery = item.dataset.query;
      if (globalSearchInput) globalSearchInput.value = state.searchQuery;
      state.page = 1;
      updateActiveFilterUI();
      fetchVideos(true);
    }
  });
}

if (savedSearchesHeader) {
  savedSearchesHeader.addEventListener("click", () => {
    const isHidden = savedSearchesContainer.style.display === "none";
    savedSearchesContainer.style.display = isHidden ? "block" : "none";
    if (savedSearchesToggleIcon) {
      savedSearchesToggleIcon.textContent = isHidden ? "\u25BE" : "\u25B8";
    }
  });
}

// Search Suggestions Dropdown Management
let suggestionDebounceTimer = null;
let activeSuggestionIndex = -1;

function hideSuggestions() {
  if (searchSuggestionsBox) {
    searchSuggestionsBox.style.display = "none";
    searchSuggestionsBox.innerHTML = "";
    activeSuggestionIndex = -1;
  }
}

function updateActiveSuggestion(items) {
  items.forEach((item, idx) => {
    item.classList.toggle("selected", idx === activeSuggestionIndex);
  });
  if (activeSuggestionIndex >= 0 && activeSuggestionIndex < items.length) {
    items[activeSuggestionIndex].scrollIntoView({ block: "nearest" });
  }
}

async function fetchSuggestions(query) {
  if (!searchSuggestionsBox) return;
  try {
    const res = await fetch(`/api/search/suggest?q=${encodeURIComponent(query)}`);
    if (!res.ok) return;
    const data = await res.json();
    const suggestions = data.suggestions || [];

    if (suggestions.length === 0) {
      hideSuggestions();
      return;
    }

    searchSuggestionsBox.innerHTML = suggestions.map((item, idx) => {
      let iconHtml = "";
      if (item.type === "channel") {
        if (item.thumbnail) {
          iconHtml = `<img src="${escapeHtml(item.thumbnail)}" class="suggestion-avatar" alt="">`;
        } else {
          iconHtml = `<svg class="suggestion-icon" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 3c1.66 0 3 1.34 3 3s-1.34 3-3 3-3-1.34-3-3 1.34-3 3-3zm0 14.2c-2.5 0-4.71-1.28-6-3.22.03-1.99 4-3.08 6-3.08 1.99 0 5.97 1.09 6 3.08-1.29 1.94-3.5 3.22-6 3.22z"/></svg>`;
        }
      } else if (item.type === "playlist") {
        iconHtml = `<svg class="suggestion-icon" viewBox="0 0 24 24"><path d="M19 9H2v2h17V9zm0-4H2v2h17V5zM2 15h13v-2H2v2zm15-2v6l5-3-5-3z"/></svg>`;
      } else {
        iconHtml = `<svg class="suggestion-icon" viewBox="0 0 24 24"><path d="M13 3a9 9 0 0 0-9 9H1l3.89 3.89.07.14L9 12H6c0-3.87 3.13-7 7-7s7 3.13 7 7-3.13 7-7 7c-1.93 0-3.68-.79-4.94-2.06l-1.42 1.42A8.954 8.954 0 0 0 13 21a9 9 0 0 0 0-18zm-1 5v5l4.28 2.54.72-1.21-3.5-2.08V8H12z"/></svg>`;
      }

      return `
        <div class="suggestion-item" data-index="${idx}" data-type="${escapeHtml(item.type)}" data-title="${escapeHtml(item.title)}" data-id="${escapeHtml(item.id || '')}">
          ${iconHtml}
          <div class="suggestion-content">
            <span class="suggestion-title">${escapeHtml(item.title)}</span>
            ${item.subtitle ? `<span class="suggestion-subtitle">${escapeHtml(item.subtitle)}</span>` : ""}
          </div>
        </div>
      `;
    }).join("");

    searchSuggestionsBox.style.display = "block";
    activeSuggestionIndex = -1;

    searchSuggestionsBox.querySelectorAll(".suggestion-item").forEach(el => {
      el.addEventListener("click", () => {
        const type = el.dataset.type;
        const title = el.dataset.title;
        const id = el.dataset.id;

        hideSuggestions();

        if (type === "channel" && id) {
          state.channelId = id;
          state.channelTitle = title;
          state.playlistId = null;
          state.playlistTitle = null;
          state.groupName = null;
          state.source = "channels";
          state.watchLaterOnly = false;
          state.savedOnly = false;
          state.searchQuery = "";
          if (globalSearchInput) globalSearchInput.value = "";
          updateSourceUI("channels");
          updateActiveFilterUI();
          fetchVideos(true);
        } else if (type === "playlist" && id) {
          state.playlistId = id;
          state.playlistTitle = title;
          state.channelId = null;
          state.channelTitle = null;
          state.groupName = null;
          state.source = "playlists";
          state.watchLaterOnly = false;
          state.savedOnly = false;
          state.searchQuery = "";
          if (globalSearchInput) globalSearchInput.value = "";
          updateSourceUI("playlists");
          updateActiveFilterUI();
          fetchVideos(true);
        } else {
          if (globalSearchInput) globalSearchInput.value = title;
          state.searchQuery = title;
          state.page = 1;
          updateActiveFilterUI();
          fetchVideos(true);
        }
      });
    });

  } catch (err) {
    console.error("Suggestion error:", err);
  }
}

if (globalSearchInput) {
  globalSearchInput.addEventListener("input", () => {
    const q = globalSearchInput.value.trim();
    clearTimeout(suggestionDebounceTimer);
    if (!q) {
      hideSuggestions();
      return;
    }
    suggestionDebounceTimer = setTimeout(() => {
      fetchSuggestions(q);
    }, 250);
  });

  globalSearchInput.addEventListener("keydown", (e) => {
    if (!searchSuggestionsBox || searchSuggestionsBox.style.display === "none") return;
    const items = searchSuggestionsBox.querySelectorAll(".suggestion-item");
    if (!items.length) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeSuggestionIndex = (activeSuggestionIndex + 1) % items.length;
      updateActiveSuggestion(items);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      activeSuggestionIndex = (activeSuggestionIndex - 1 + items.length) % items.length;
      updateActiveSuggestion(items);
    } else if (e.key === "Enter" && activeSuggestionIndex >= 0) {
      e.preventDefault();
      items[activeSuggestionIndex].click();
    } else if (e.key === "Escape") {
      hideSuggestions();
    }
  });
}

document.addEventListener("click", (e) => {
  if (!e.target.closest(".search-box-wrapper")) {
    hideSuggestions();
  }
});

// Collapsible sidebars
const playlistsHeader = document.getElementById("playlistsHeader");
if (playlistsHeader) {
  playlistsHeader.addEventListener("click", () => {
    const isHidden = playlistsGroupsContainer.style.display === "none";
    playlistsGroupsContainer.style.display = isHidden ? "block" : "none";
    document.getElementById("playlistsToggleIcon").textContent = isHidden ? "\u25BE" : "\u25B8";
  });
}

const channelsHeader = document.getElementById("channelsHeader");
if (channelsHeader) {
  channelsHeader.addEventListener("click", () => {
    const isHidden = channelGroupsContainer.style.display === "none";
    channelGroupsContainer.style.display = isHidden ? "block" : "none";
    document.getElementById("channelsToggleIcon").textContent = isHidden ? "\u25BE" : "\u25B8";
  });
}

// Sync Status Listener
window.addEventListener("sync-status-update", (e) => {
  const status = e.detail;
  if (status.is_syncing) {
    syncStatusText.textContent = status.progress_message || "Syncing...";
  } else if (status.last_synced_at) {
    syncStatusText.textContent = `Synced ${formatRelativeTime(status.last_synced_at)}`;
  } else {
    syncStatusText.textContent = "Ready";
  }
});

// Bootstrapping
initFromUrl();
loadChannels();
loadPlaylists();
loadSavedVideosCount();
loadSavedSearches();
fetchVideos(true);
