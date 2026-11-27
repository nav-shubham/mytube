// DOM Elements
const channelTabCount = document.getElementById("channelTabCount");
const playlistTabCount = document.getElementById("playlistTabCount");
const savedTabCount = document.getElementById("savedTabCount");
const synonymsTabCount = document.getElementById("synonymsTabCount");

const channelsTableBody = document.getElementById("channelsTableBody");
const playlistsTableBody = document.getElementById("playlistsTableBody");
const savedVideosTableBody = document.getElementById("savedVideosTableBody");
const synonymsTableBody = document.getElementById("synonymsTableBody");

const addSynonymForm = document.getElementById("addSynonymForm");
const synonymTermInput = document.getElementById("synonymTermInput");
const synonymAliasInput = document.getElementById("synonymAliasInput");
const addSynonymBtn = document.getElementById("addSynonymBtn");
const synonymStatus = document.getElementById("synonymStatus");

const syncAllChannelsBtn = document.getElementById("syncAllChannelsBtn");

// Smart Add Elements
const smartAddForm = document.getElementById("smartAddForm");
const smartAddInput = document.getElementById("smartAddInput");
const smartAddGroup = document.getElementById("smartAddGroup");
const smartAddBtn = document.getElementById("smartAddBtn");
const smartAddStatus = document.getElementById("smartAddStatus");
const manageAmbiguousBox = document.getElementById("manageAmbiguousBox");
const manageAddVideoOnlyBtn = document.getElementById("manageAddVideoOnlyBtn");
const manageAddPlaylistOnlyBtn = document.getElementById("manageAddPlaylistOnlyBtn");

// Edit Channel Modal
const editChannelModal = document.getElementById("editChannelModal");
const editChannelId = document.getElementById("editChannelId");
const editChannelTitle = document.getElementById("editChannelTitle");
const editGroupName = document.getElementById("editGroupName");
const cancelEditBtn = document.getElementById("cancelEditBtn");
const saveEditBtn = document.getElementById("saveEditBtn");

// Edit Playlist Modal
const editPlaylistModal = document.getElementById("editPlaylistModal");
const editPlaylistId = document.getElementById("editPlaylistId");
const editPlaylistTitle = document.getElementById("editPlaylistTitle");
const editPlaylistGroupName = document.getElementById("editPlaylistGroupName");
const cancelEditPlaylistBtn = document.getElementById("cancelEditPlaylistBtn");
const saveEditPlaylistBtn = document.getElementById("saveEditPlaylistBtn");

let channelsList = [];
let playlistsList = [];
let savedVideosList = [];

function escapeHtml(str) {
  if (!str) return "";
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function formatRelativeTime(dateString) {
  if (!dateString) return "Never";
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

function formatDuration(seconds) {
  if (!seconds || seconds <= 0) return "--:--";
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function renderBackfillProgressCell(item) {
  const status = item.backfill_status || "pending";
  const fetched = item.backfill_fetched_count || 0;
  const total = item.backfill_total_count || 0;

  let pct = 0;
  if (total > 0) {
    pct = Math.min(100, Math.round((fetched / total) * 100));
  } else if (status === "done") {
    pct = 100;
  }

  let badgeClass = "badge-pending";
  let statusText = "Pending";
  if (status === "running") {
    badgeClass = "badge-running";
    statusText = "Running";
  } else if (status === "done") {
    badgeClass = "badge-done";
    statusText = "Done";
  } else if (status === "error") {
    badgeClass = "badge-error";
    statusText = "Error";
  } else if (status === "paused") {
    badgeClass = "badge-paused";
    statusText = "Paused";
  }

  let progressLabel = "";
  if (total > 0) {
    progressLabel = `${fetched.toLocaleString()} / ${total.toLocaleString()} (${pct}%)`;
  } else if (status === "done") {
    progressLabel = `${fetched.toLocaleString()} (100%)`;
  } else {
    progressLabel = `${fetched.toLocaleString()} fetched`;
  }

  return `
    <div class="backfill-progress-cell">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; gap: 8px;">
        <span style="font-size: 0.8rem; font-weight: 500;">${progressLabel}</span>
        <span class="backfill-status-badge ${badgeClass}">${statusText}</span>
      </div>
      <div class="backfill-progress-bar-bg">
        <div class="backfill-progress-bar-fill ${badgeClass}" style="width: ${status === 'done' ? 100 : pct}%;"></div>
      </div>
    </div>
  `;
}

// Tab Switching
document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(c => {
      c.classList.remove("active");
      c.style.display = "none";
    });

    btn.classList.add("active");
    const target = document.getElementById(btn.dataset.tab);
    if (target) {
      target.classList.add("active");
      target.style.display = "block";
    }
  });
});

// ----------------- LOAD & RENDER CHANNELS ----------------- //

async function loadChannelsTable() {
  try {
    const res = await fetch("/api/channels");
    if (!res.ok) throw new Error("Failed to load channels");
    const data = await res.json();
    channelsList = data.channels || [];
    channelTabCount.textContent = channelsList.length;

    renderChannels(channelsList);
  } catch (err) {
    channelsTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align:center; color:var(--accent-red); padding:30px;">
        Error loading channels: ${escapeHtml(err.message)}
      </td></tr>
    `;
  }
}

function renderChannels(channels) {
  if (channels.length === 0) {
    channelsTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 40px;">
        No channels added yet. Add a channel above!
      </td></tr>
    `;
    return;
  }

  channelsTableBody.innerHTML = "";
  channels.forEach(ch => {
    const row = document.createElement("tr");

    const avatarHtml = ch.thumbnail 
      ? `<img class="channel-table-avatar" src="${escapeHtml(ch.thumbnail)}" alt="">` 
      : `<div class="channel-table-avatar" style="background:#555;"></div>`;

    row.innerHTML = `
      <td>
        <div class="channel-info-cell">
          ${avatarHtml}
          <div>
            <div style="font-weight: 600;">
              <a href="/?channel=${ch.id}" style="color: inherit;">${escapeHtml(ch.title)}</a>
            </div>
            <div style="font-size: 0.78rem; color: var(--text-muted);">
              ${escapeHtml(ch.handle || ch.id)}
            </div>
          </div>
        </div>
      </td>
      <td>
        <span class="btn-pill" style="font-size: 0.75rem; padding: 2px 10px;">${escapeHtml(ch.group_name || 'General')}</span>
      </td>
      <td style="min-width: 170px;">${renderBackfillProgressCell(ch)}</td>
      <td style="font-size: 0.9rem;">
        <strong>${ch.video_count || 0}</strong>
        ${ch.unwatched_count > 0 ? `<span style="color:var(--text-muted); font-size: 0.8rem;"> (${ch.unwatched_count} new)</span>` : ''}
      </td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${formatRelativeTime(ch.last_synced_at)}</td>
      <td style="text-align: right;">
        <div class="table-actions" style="justify-content: flex-end;">
          <button class="btn-pill" data-action="backfill-ch" data-id="${ch.id}" title="Prioritize channel for background backfill">
            Backfill now
          </button>
          <button class="btn-pill" data-action="sync-ch" data-id="${ch.id}" title="Incremental sync for newly published videos">
            Sync
          </button>
          <button class="btn-pill" data-action="edit-ch" data-id="${ch.id}">
            Edit
          </button>
          <button class="btn-pill" style="color: var(--accent-red);" data-action="delete-ch" data-id="${ch.id}" data-title="${escapeHtml(ch.title)}">
            Remove
          </button>
        </div>
      </td>
    `;
    channelsTableBody.appendChild(row);
  });

  bindChannelTableActions();
}

function bindChannelTableActions() {
  document.querySelectorAll("[data-action='sync-ch']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      btn.textContent = "Syncing...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/sync/${id}`, { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          btn.textContent = "Started";
        } else {
          alert(data.error || data.message);
          btn.textContent = "Sync";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Failed to sync: " + err.message);
        btn.textContent = "Sync";
        btn.disabled = false;
      }
    };
  });

  document.querySelectorAll("[data-action='backfill-ch']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      btn.textContent = "Queued...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/channels/${id}/backfill`, { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          btn.textContent = "Prioritized";
          setTimeout(() => {
            loadChannelsTable();
          }, 1000);
        } else {
          alert(data.error || data.message);
          btn.textContent = "Backfill now";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Failed to prioritize backfill: " + err.message);
        btn.textContent = "Backfill now";
        btn.disabled = false;
      }
    };
  });

  document.querySelectorAll("[data-action='edit-ch']").forEach(btn => {
    btn.onclick = () => {
      const id = btn.dataset.id;
      const ch = channelsList.find(c => c.id === id);
      if (!ch) return;

      editChannelId.value = ch.id;
      editChannelTitle.textContent = ch.title;
      editGroupName.value = ch.group_name || "General";

      editChannelModal.style.display = "flex";
    };
  });

  document.querySelectorAll("[data-action='delete-ch']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      const title = btn.dataset.title;
      if (!confirm(`Are you sure you want to remove channel '${title}'?\nVideos not referenced by playlists or saved videos will be deleted.`)) {
        return;
      }

      btn.textContent = "Removing...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/channels/${id}`, { method: "DELETE" });
        const data = await res.json();
        if (res.ok) {
          loadChannelsTable();
        } else {
          alert(data.error || "Failed to remove channel.");
          btn.textContent = "Remove";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Error removing channel: " + err.message);
        btn.textContent = "Remove";
        btn.disabled = false;
      }
    };
  });
}

// ----------------- LOAD & RENDER PLAYLISTS ----------------- //

async function loadPlaylistsTable() {
  try {
    const res = await fetch("/api/playlists");
    if (!res.ok) throw new Error("Failed to load playlists");
    const data = await res.json();
    playlistsList = data.playlists || [];
    playlistTabCount.textContent = playlistsList.length;

    renderPlaylists(playlistsList);
  } catch (err) {
    playlistsTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align:center; color:var(--accent-red); padding:30px;">
        Error loading playlists: ${escapeHtml(err.message)}
      </td></tr>
    `;
  }
}

function renderPlaylists(playlists) {
  if (playlists.length === 0) {
    playlistsTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 40px;">
        No playlists added yet. Paste a playlist link above to add one!
      </td></tr>
    `;
    return;
  }

  playlistsTableBody.innerHTML = "";
  playlists.forEach(pl => {
    const row = document.createElement("tr");

    const thumbHtml = pl.thumbnail
      ? `<img class="channel-table-avatar" style="border-radius:4px;" src="${escapeHtml(pl.thumbnail)}" alt="">`
      : `<div class="channel-table-avatar" style="border-radius:4px; background:#444;"></div>`;

    row.innerHTML = `
      <td>
        <div class="channel-info-cell">
          ${thumbHtml}
          <div>
            <div style="font-weight: 600;">
              <a href="/?playlist=${pl.id}" style="color: inherit;">${escapeHtml(pl.title)}</a>
            </div>
            <div style="font-size: 0.78rem; color: var(--text-muted);">
              ${escapeHtml(pl.id)}
            </div>
          </div>
        </div>
      </td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${escapeHtml(pl.channel_title || 'Unknown Channel')}</td>
      <td>
        <span class="btn-pill" style="font-size: 0.75rem; padding: 2px 10px;">${escapeHtml(pl.group_name || 'Playlists')}</span>
      </td>
      <td style="min-width: 170px;">${renderBackfillProgressCell(pl)}</td>
      <td style="font-size: 0.9rem;">
        <strong>${pl.video_count || 0}</strong>
        ${pl.unwatched_count > 0 ? `<span style="color:var(--text-muted); font-size: 0.8rem;"> (${pl.unwatched_count} new)</span>` : ''}
      </td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${formatRelativeTime(pl.last_synced_at)}</td>
      <td style="text-align: right;">
        <div class="table-actions" style="justify-content: flex-end;">
          <button class="btn-pill" data-action="backfill-pl" data-id="${pl.id}" title="Prioritize playlist for background backfill">
            Backfill now
          </button>
          <button class="btn-pill" data-action="sync-pl" data-id="${pl.id}" title="Sync playlist videos">
            Sync Now
          </button>
          <button class="btn-pill" data-action="edit-pl" data-id="${pl.id}">
            Edit Group
          </button>
          <button class="btn-pill" style="color: var(--accent-red);" data-action="delete-pl" data-id="${pl.id}" data-title="${escapeHtml(pl.title)}">
            Remove
          </button>
        </div>
      </td>
    `;
    playlistsTableBody.appendChild(row);
  });

  bindPlaylistTableActions();
}

function bindPlaylistTableActions() {
  document.querySelectorAll("[data-action='backfill-pl']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      btn.textContent = "Queued...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/playlists/${id}/backfill`, { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          btn.textContent = "Prioritized";
          setTimeout(() => {
            loadPlaylistsTable();
          }, 1000);
        } else {
          alert(data.error || data.message);
          btn.textContent = "Backfill now";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Failed to prioritize playlist backfill: " + err.message);
        btn.textContent = "Backfill now";
        btn.disabled = false;
      }
    };
  });

  document.querySelectorAll("[data-action='sync-pl']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      btn.textContent = "Syncing...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/playlists/${id}/sync?full=true`, { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          btn.textContent = "Started";
        } else {
          alert(data.error || data.message);
          btn.textContent = "Sync Now";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Failed to sync playlist: " + err.message);
        btn.textContent = "Sync Now";
        btn.disabled = false;
      }
    };
  });

  document.querySelectorAll("[data-action='edit-pl']").forEach(btn => {
    btn.onclick = () => {
      const id = btn.dataset.id;
      const pl = playlistsList.find(p => p.id === id);
      if (!pl) return;

      editPlaylistId.value = pl.id;
      editPlaylistTitle.textContent = pl.title;
      editPlaylistGroupName.value = pl.group_name || "Playlists";
      editPlaylistModal.style.display = "flex";
    };
  });

  document.querySelectorAll("[data-action='delete-pl']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      const title = btn.dataset.title;
      if (!confirm(`Are you sure you want to remove playlist '${title}'?\nOnly videos not belonging to any other channel or saved list will be deleted.`)) {
        return;
      }

      btn.textContent = "Removing...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/playlists/${id}`, { method: "DELETE" });
        const data = await res.json();
        if (res.ok) {
          loadPlaylistsTable();
        } else {
          alert(data.error || "Failed to remove playlist.");
          btn.textContent = "Remove";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Error removing playlist: " + err.message);
        btn.textContent = "Remove";
        btn.disabled = false;
      }
    };
  });
}

// ----------------- LOAD & RENDER SAVED VIDEOS ----------------- //

async function loadSavedVideosTable() {
  try {
    const res = await fetch("/api/saved-videos");
    if (!res.ok) throw new Error("Failed to load saved videos");
    const data = await res.json();
    savedVideosList = data.saved_videos || [];
    savedTabCount.textContent = savedVideosList.length;

    renderSavedVideos(savedVideosList);
  } catch (err) {
    savedVideosTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align:center; color:var(--accent-red); padding:30px;">
        Error loading saved videos: ${escapeHtml(err.message)}
      </td></tr>
    `;
  }
}

function renderSavedVideos(videos) {
  if (videos.length === 0) {
    savedVideosTableBody.innerHTML = `
      <tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 40px;">
        No saved single videos. Paste a video link above to add one!
      </td></tr>
    `;
    return;
  }

  savedVideosTableBody.innerHTML = "";
  videos.forEach(v => {
    const row = document.createElement("tr");

    const thumbHtml = v.thumbnail
      ? `<img class="channel-table-avatar" style="border-radius:4px; aspect-ratio:16/9; width:64px; height:auto;" src="${escapeHtml(v.thumbnail)}" alt="">`
      : `<div class="channel-table-avatar" style="border-radius:4px; width:64px; background:#444;"></div>`;

    row.innerHTML = `
      <td>
        <div class="channel-info-cell">
          ${thumbHtml}
          <div>
            <div style="font-weight: 600;">
              <a href="/watch/${v.id}" style="color: inherit;">${escapeHtml(v.title)}</a>
            </div>
            <div style="font-size: 0.78rem; color: var(--text-muted);">
              ${escapeHtml(v.id)} ${v.is_short ? '<span style="color:var(--accent-red); font-weight:600;">[Short]</span>' : ''}
            </div>
          </div>
        </div>
      </td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${escapeHtml(v.channel_title || 'Unknown Channel')}</td>
      <td>
        <span class="btn-pill" style="font-size: 0.75rem; padding: 2px 10px;">${escapeHtml(v.saved_group || 'Saved')}</span>
      </td>
      <td style="font-size: 0.85rem;">${formatDuration(v.duration_seconds)}</td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${formatRelativeTime(v.saved_at)}</td>
      <td style="text-align: right;">
        <div class="table-actions" style="justify-content: flex-end;">
          <a href="/watch/${v.id}" class="btn-pill">Watch</a>
          <button class="btn-pill" style="color: var(--accent-red);" data-action="delete-sv" data-id="${v.id}" data-title="${escapeHtml(v.title)}">
            Remove
          </button>
        </div>
      </td>
    `;
    savedVideosTableBody.appendChild(row);
  });

  bindSavedVideosActions();
}

function bindSavedVideosActions() {
  document.querySelectorAll("[data-action='delete-sv']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      const title = btn.dataset.title;
      if (!confirm(`Are you sure you want to remove '${title}' from your saved videos?`)) return;

      btn.textContent = "Removing...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/saved-videos/${id}`, { method: "DELETE" });
        const data = await res.json();
        if (res.ok) {
          loadSavedVideosTable();
        } else {
          alert(data.error || "Failed to remove saved video.");
          btn.textContent = "Remove";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Error: " + err.message);
        btn.textContent = "Remove";
        btn.disabled = false;
      }
    };
  });
}

// ----------------- SMART ADD SUBMISSION ----------------- //

async function executeSmartAdd(targetType = null) {
  const inputVal = smartAddInput.value.trim();
  if (!inputVal) return;

  smartAddBtn.disabled = true;
  smartAddBtn.textContent = "Adding...";
  smartAddStatus.style.display = "block";
  smartAddStatus.style.color = "var(--text-secondary)";
  smartAddStatus.textContent = "Resolving link on YouTube...";
  manageAmbiguousBox.style.display = "none";

  try {
    const res = await fetch("/api/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        input: inputVal,
        group_name: smartAddGroup.value.trim(),
        target_type: targetType
      })
    });

    const data = await res.json();

    if (data.ambiguous) {
      manageAmbiguousBox.style.display = "block";
      smartAddStatus.style.display = "none";
      smartAddBtn.disabled = false;
      smartAddBtn.textContent = "+ Add Link";
      return;
    }

    if (res.ok) {
      smartAddStatus.style.color = "var(--accent-green)";
      smartAddStatus.textContent = data.message || "Added successfully!";
      smartAddInput.value = "";

      // Refresh corresponding table & count
      loadChannelsTable();
      loadPlaylistsTable();
      loadSavedVideosTable();

      setTimeout(() => {
        smartAddStatus.style.display = "none";
      }, 5000);
    } else {
      smartAddStatus.style.color = "var(--accent-red)";
      smartAddStatus.textContent = data.error || "Failed to add content.";
    }
  } catch (err) {
    smartAddStatus.style.color = "var(--accent-red)";
    smartAddStatus.textContent = "Error: " + err.message;
  } finally {
    smartAddBtn.disabled = false;
    smartAddBtn.textContent = "+ Add Link";
  }
}

smartAddForm.addEventListener("submit", (e) => {
  e.preventDefault();
  executeSmartAdd();
});

manageAddVideoOnlyBtn.addEventListener("click", () => {
  executeSmartAdd("video");
});

manageAddPlaylistOnlyBtn.addEventListener("click", () => {
  executeSmartAdd("playlist");
});

// Edit Channel Modal
cancelEditBtn.addEventListener("click", () => {
  editChannelModal.style.display = "none";
});

saveEditBtn.addEventListener("click", async () => {
  const id = editChannelId.value;
  const group = editGroupName.value.trim() || "General";

  saveEditBtn.disabled = true;
  saveEditBtn.textContent = "Saving...";

  try {
    const res = await fetch(`/api/channels/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ group_name: group })
    });
    if (res.ok) {
      editChannelModal.style.display = "none";
      loadChannelsTable();
    } else {
      const err = await res.json();
      alert(err.error || "Failed to update channel");
    }
  } catch (e) {
    alert("Error: " + e.message);
  } finally {
    saveEditBtn.disabled = false;
    saveEditBtn.textContent = "Save Changes";
  }
});

// Edit Playlist Modal
cancelEditPlaylistBtn.addEventListener("click", () => {
  editPlaylistModal.style.display = "none";
});

saveEditPlaylistBtn.addEventListener("click", async () => {
  const id = editPlaylistId.value;
  const group = editPlaylistGroupName.value.trim() || "Playlists";

  saveEditPlaylistBtn.disabled = true;
  saveEditPlaylistBtn.textContent = "Saving...";

  try {
    const res = await fetch(`/api/playlists/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ group_name: group })
    });
    if (res.ok) {
      editPlaylistModal.style.display = "none";
      loadPlaylistsTable();
    } else {
      const err = await res.json();
      alert(err.error || "Failed to update playlist");
    }
  } catch (e) {
    alert("Error: " + e.message);
  } finally {
    saveEditPlaylistBtn.disabled = false;
    saveEditPlaylistBtn.textContent = "Save Changes";
  }
});

// Sync All Channels Button
syncAllChannelsBtn.addEventListener("click", async () => {
  try {
    syncAllChannelsBtn.disabled = true;
    syncAllChannelsBtn.textContent = "Syncing...";
    const res = await fetch("/api/sync", { method: "POST" });
    const data = await res.json();
    if (res.ok) {
      alert("Sync started for all channels and playlists!");
    } else {
      alert(data.error || data.message);
    }
  } catch (err) {
    alert("Error: " + err.message);
  } finally {
    syncAllChannelsBtn.disabled = false;
    syncAllChannelsBtn.textContent = "Sync All Channels";
  }
});

// ----------------- SYNONYMS MANAGEMENT ----------------- //

async function loadSynonymsTable() {
  try {
    const res = await fetch("/api/synonyms");
    if (!res.ok) throw new Error("Failed to load synonyms");
    const data = await res.json();
    const synonyms = data.synonyms || [];

    if (synonymsTabCount) {
      synonymsTabCount.textContent = synonyms.length;
    }

    if (!synonymsTableBody) return;

    if (synonyms.length === 0) {
      synonymsTableBody.innerHTML = `
        <tr>
          <td colspan="3" style="text-align: center; color: var(--text-muted); padding: 30px;">
            No synonyms added yet. Add domain terms above to expand search results.
          </td>
        </tr>
      `;
      return;
    }

    synonymsTableBody.innerHTML = synonyms.map(s => `
      <tr>
        <td style="font-weight: 600; color: var(--accent-blue);">
          ${escapeHtml(s.term)}
        </td>
        <td style="color: var(--text-primary);">
          ${escapeHtml(s.alias)}
        </td>
        <td style="text-align: right;">
          <button class="btn-pill btn-danger btn-sm" data-action="delete-syn" data-id="${s.id}" data-term="${escapeHtml(s.term)}" data-alias="${escapeHtml(s.alias)}">
            Delete
          </button>
        </td>
      </tr>
    `).join("");

  } catch (err) {
    if (synonymsTableBody) {
      synonymsTableBody.innerHTML = `
        <tr>
          <td colspan="3" style="text-align: center; color: var(--accent-red); padding: 20px;">
            Error loading synonyms: ${escapeHtml(err.message)}
          </td>
        </tr>
      `;
    }
  }
}

if (addSynonymForm) {
  addSynonymForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const term = synonymTermInput.value.trim();
    const alias = synonymAliasInput.value.trim();
    if (!term || !alias) return;

    addSynonymBtn.disabled = true;
    addSynonymBtn.textContent = "Adding...";
    synonymStatus.style.display = "none";

    try {
      const res = await fetch("/api/synonyms", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ term, alias })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to add synonym");

      synonymTermInput.value = "";
      synonymAliasInput.value = "";
      synonymStatus.textContent = "Synonym added successfully!";
      synonymStatus.style.color = "var(--accent-green)";
      synonymStatus.style.display = "block";
      setTimeout(() => { synonymStatus.style.display = "none"; }, 3000);

      loadSynonymsTable();
    } catch (err) {
      synonymStatus.textContent = "Error: " + err.message;
      synonymStatus.style.color = "var(--accent-red)";
      synonymStatus.style.display = "block";
    } finally {
      addSynonymBtn.disabled = false;
      addSynonymBtn.textContent = "+ Add Synonym";
    }
  });
}

if (synonymsTableBody) {
  synonymsTableBody.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-action='delete-syn']");
    if (!btn) return;

    const id = btn.dataset.id;
    const term = btn.dataset.term;
    const alias = btn.dataset.alias;
    if (!confirm(`Delete synonym "${term}" <-> "${alias}"?`)) return;

    try {
      const res = await fetch(`/api/synonyms/${id}`, {
        method: "DELETE"
      });
      if (res.ok) {
        loadSynonymsTable();
      } else {
        const err = await res.json();
        alert(err.error || "Failed to delete synonym");
      }
    } catch (err) {
      alert("Error: " + err.message);
    }
  });
}

// Initial Loading
loadChannelsTable();
loadPlaylistsTable();
loadSavedVideosTable();
loadSynonymsTable();

// Periodic live status refresh
setInterval(() => {
  const hasRunningChannel = channelsList.some(c => c.backfill_status === "running" || c.backfill_status === "pending");
  const hasRunningPlaylist = playlistsList.some(p => p.backfill_status === "running" || p.backfill_status === "pending");
  if (hasRunningChannel) {
    loadChannelsTable();
  }
  if (hasRunningPlaylist) {
    loadPlaylistsTable();
  }
}, 5000);
