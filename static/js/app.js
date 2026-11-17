// App State
const state = {
  channelId: null,
  channelTitle: null,
  groupName: null,
  watchLaterOnly: false,
  unwatchedOnly: false,
  includeShorts: false,
  dateRange: "all",
  searchQuery: "",
  page: 1,
  limit: 24,
  isLoading: false,
  hasMore: false,
  channels: []
};

// DOM Elements
const videoGrid = document.getElementById("videoGrid");
const loadMoreContainer = document.getElementById("loadMoreContainer");
const loadMoreBtn = document.getElementById("loadMoreBtn");
const unwatchedToggle = document.getElementById("unwatchedToggle");
const shortsToggle = document.getElementById("shortsToggle");
const dateRangeFilters = document.getElementById("dateRangeFilters");
const channelGroupsContainer = document.getElementById("channelGroupsContainer");
const navAllVideos = document.getElementById("navAllVideos");
const navWatchLater = document.getElementById("navWatchLater");
const watchLaterBadge = document.getElementById("watchLaterBadge");
const activeFilterHeading = document.getElementById("activeFilterHeading");
const activeFilterTitle = document.getElementById("activeFilterTitle");
const clearFilterBtn = document.getElementById("clearFilterBtn");
const globalSearchInput = document.getElementById("globalSearchInput");
const globalSearchForm = document.getElementById("globalSearchForm");
const syncStatusText = document.getElementById("syncStatusText");

// Initialize from URL search params
function initFromUrl() {
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.has("q")) {
    state.searchQuery = urlParams.get("q");
    if (globalSearchInput) globalSearchInput.value = state.searchQuery;
  }
  if (urlParams.has("channel")) {
    state.channelId = urlParams.get("channel");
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

// Update UI Header
function updateActiveFilterUI() {
  let title = "";
  if (state.watchLaterOnly) {
    title = "Watch Later";
  } else if (state.channelTitle) {
    title = `Channel: ${state.channelTitle}`;
  } else if (state.channelId) {
    const ch = state.channels.find(c => c.id === state.channelId);
    title = `Channel: ${ch ? ch.title : state.channelId}`;
  } else if (state.groupName) {
    title = `Group: ${state.groupName}`;
  } else if (state.searchQuery) {
    title = `Search: "${state.searchQuery}"`;
  }

  if (title) {
    activeFilterTitle.textContent = title;
    activeFilterHeading.style.display = "block";
  } else {
    activeFilterHeading.style.display = "none";
  }

  // Update active sidebar selection
  document.querySelectorAll(".nav-item").forEach(item => item.classList.remove("active"));
  if (state.watchLaterOnly) {
    navWatchLater.classList.add("active");
  } else if (!state.channelId && !state.groupName && !state.searchQuery) {
    navAllVideos.classList.add("active");
  } else if (state.channelId) {
    const el = document.getElementById(`nav-ch-${state.channelId}`);
    if (el) el.classList.add("active");
  } else if (state.groupName) {
    const el = document.getElementById(`nav-grp-${state.groupName}`);
    if (el) el.classList.add("active");
  }
}

function updateDateRangeUI(range) {
  dateRangeFilters.querySelectorAll(".chip-btn").forEach(btn => {
    if (btn.dataset.range === range) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });
}

// Fetch and render Channels for sidebar
async function loadChannels() {
  try {
    const res = await fetch("/api/channels");
    if (!res.ok) return;
    const data = await res.json();
    state.channels = data.channels || [];

    // Group channels by group_name
    const groups = {};
    let totalUnwatched = 0;

    state.channels.forEach(ch => {
      const g = ch.group_name || "General";
      if (!groups[g]) groups[g] = [];
      groups[g].push(ch);
      totalUnwatched += (ch.unwatched_count || 0);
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
        state.groupName = null;
        state.watchLaterOnly = false;
        state.page = 1;
        updateActiveFilterUI();
        fetchVideos(true);
      });

      section.appendChild(chItem);
    });

    channelGroupsContainer.appendChild(section);
  });
}

// Fetch Videos
async function fetchVideos(reset = false) {
  if (state.isLoading) return;
  state.isLoading = true;

  if (reset) {
    state.page = 1;
    videoGrid.innerHTML = `
      <div class="empty-state">
        <div class="spinning" style="display:inline-block; font-size: 2rem;">&#8635;</div>
        <p style="margin-top: 10px;">Loading videos...</p>
      </div>
    `;
    loadMoreContainer.style.display = "none";
  } else {
    loadMoreBtn.textContent = "Loading...";
  }

  const params = new URLSearchParams({
    page: state.page,
    limit: state.limit,
    shorts: state.includeShorts ? "1" : "0",
    unwatched: state.unwatchedOnly ? "1" : "0",
    range: state.dateRange
  });

  if (state.channelId) params.append("channel", state.channelId);
  if (state.groupName) params.append("group", state.groupName);
  if (state.watchLaterOnly) params.append("watch_later", "1");
  if (state.searchQuery) params.append("q", state.searchQuery);

  try {
    const res = await fetch(`/api/videos?${params.toString()}`);
    if (!res.ok) throw new Error("Failed to load videos");
    const data = await res.json();

    if (reset) {
      videoGrid.innerHTML = "";
    }

    const videos = data.videos || [];
    state.hasMore = data.has_more;

    if (state.watchLaterOnly) {
      watchLaterBadge.textContent = data.total;
      watchLaterBadge.style.display = data.total > 0 ? "inline-block" : "none";
    }

    if (videos.length === 0 && reset) {
      if (state.channels.length === 0) {
        videoGrid.innerHTML = `
          <div class="empty-state">
            <svg viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z"/></svg>
            <h3>No channels added yet</h3>
            <p style="margin: 8px 0 16px;">Add your favorite YouTube channels to start building your clean personal feed.</p>
            <a href="/channels" class="btn-pill btn-primary">+ Add Channels</a>
          </div>
        `;
      } else {
        videoGrid.innerHTML = `
          <div class="empty-state">
            <svg viewBox="0 0 24 24"><path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>
            <h3>No videos found</h3>
            <p>Try adjusting your search query, date filter, or turning off unwatched-only.</p>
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

    const channelAvatar = v.channel_thumbnail 
      ? `<img class="channel-avatar-sm" src="${escapeHtml(v.channel_thumbnail)}" alt="" loading="lazy">` 
      : `<div class="channel-avatar-sm"></div>`;

    card.innerHTML = `
      <div class="thumbnail-wrapper">
        <a href="/watch/${v.id}">
          <img class="video-thumbnail" src="${escapeHtml(v.thumbnail || '/static/placeholder.svg')}" alt="${escapeHtml(v.title)}" loading="lazy">
        </a>
        ${badgeHtml}
        ${shortBadgeHtml}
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
          <a href="/watch/${v.id}">
            <h3 class="video-title" title="${escapeHtml(v.title)}">${escapeHtml(v.title)}</h3>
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
            // Remove card from watch later view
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
          // If unwatched-only is active, remove it
          if (state.unwatchedOnly && !isWatched) {
            card.remove();
          }
        }
      } catch (err) {
        console.error("Watched state update failed:", err);
      }
    };
  });

  // Channel link filters
  document.querySelectorAll(".channel-link-filter").forEach(link => {
    link.onclick = (e) => {
      e.preventDefault();
      state.channelId = link.dataset.channelId;
      state.channelTitle = link.dataset.channelTitle;
      state.groupName = null;
      state.watchLaterOnly = false;
      state.page = 1;
      updateActiveFilterUI();
      fetchVideos(true);
    };
  });
}

// Event Listeners
navAllVideos.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.groupName = null;
  state.watchLaterOnly = false;
  state.searchQuery = "";
  if (globalSearchInput) globalSearchInput.value = "";
  updateActiveFilterUI();
  fetchVideos(true);
});

navWatchLater.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.groupName = null;
  state.watchLaterOnly = true;
  updateActiveFilterUI();
  fetchVideos(true);
});

clearFilterBtn.addEventListener("click", () => {
  state.channelId = null;
  state.channelTitle = null;
  state.groupName = null;
  state.watchLaterOnly = false;
  state.searchQuery = "";
  if (globalSearchInput) globalSearchInput.value = "";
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
    state.searchQuery = globalSearchInput.value.trim();
    state.page = 1;
    updateActiveFilterUI();
    fetchVideos(true);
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
fetchVideos(true);
