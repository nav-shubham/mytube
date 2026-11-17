// DOM Elements
const channelsTableBody = document.getElementById("channelsTableBody");
const channelCountEl = document.getElementById("channelCount");
const addChannelForm = document.getElementById("addChannelForm");
const channelInput = document.getElementById("channelInput");
const groupInput = document.getElementById("groupInput");
const maxVideosInput = document.getElementById("maxVideosInput");
const addChannelBtn = document.getElementById("addChannelBtn");
const addChannelStatus = document.getElementById("addChannelStatus");
const syncAllChannelsBtn = document.getElementById("syncAllChannelsBtn");

// Modal Elements
const editModal = document.getElementById("editChannelModal");
const editChannelId = document.getElementById("editChannelId");
const editChannelTitle = document.getElementById("editChannelTitle");
const editGroupName = document.getElementById("editGroupName");
const editMaxVideos = document.getElementById("editMaxVideos");
const cancelEditBtn = document.getElementById("cancelEditBtn");
const saveEditBtn = document.getElementById("saveEditBtn");

let channelsList = [];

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
  return `${diffDays}d ago`;
}

async function loadChannelsTable() {
  try {
    const res = await fetch("/api/channels");
    if (!res.ok) throw new Error("Failed to load channels");
    const data = await res.json();
    channelsList = data.channels || [];
    channelCountEl.textContent = channelsList.length;

    renderChannels(channelsList);
  } catch (err) {
    channelsTableBody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align: center; color: var(--accent-red); padding: 30px;">
          Error loading channels: ${escapeHtml(err.message)}
        </td>
      </tr>
    `;
  }
}

function renderChannels(channels) {
  if (channels.length === 0) {
    channelsTableBody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 40px;">
          No channels added yet. Add your first YouTube channel above!
        </td>
      </tr>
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
      <td style="font-size: 0.9rem;">${ch.max_videos || 200}</td>
      <td style="font-size: 0.9rem;">
        <strong>${ch.video_count || 0}</strong>
        ${ch.unwatched_count > 0 ? `<span style="color:var(--text-muted); font-size: 0.8rem;"> (${ch.unwatched_count} new)</span>` : ''}
      </td>
      <td style="font-size: 0.85rem; color: var(--text-secondary);">${formatRelativeTime(ch.last_synced_at)}</td>
      <td style="text-align: right;">
        <div class="table-actions" style="justify-content: flex-end;">
          <button class="btn-pill" data-action="sync-ch" data-id="${ch.id}" title="Incremental sync for this channel">
            Sync
          </button>
          <button class="btn-pill" data-action="history-ch" data-id="${ch.id}" title="Fetch all historical uploads">
            Full History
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

  bindTableActions();
}

function bindTableActions() {
  // Sync channel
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

  // Load full history
  document.querySelectorAll("[data-action='history-ch']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      if (!confirm("Load full history will paginate through all uploads from this channel. Proceed?")) return;
      btn.textContent = "Loading...";
      btn.disabled = true;
      try {
        const res = await fetch(`/api/sync/${id}?full=true`, { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          btn.textContent = "Started";
        } else {
          alert(data.error || data.message);
          btn.textContent = "Full History";
          btn.disabled = false;
        }
      } catch (err) {
        alert("Failed to start full sync: " + err.message);
        btn.textContent = "Full History";
        btn.disabled = false;
      }
    };
  });

  // Edit channel
  document.querySelectorAll("[data-action='edit-ch']").forEach(btn => {
    btn.onclick = () => {
      const id = btn.dataset.id;
      const ch = channelsList.find(c => c.id === id);
      if (!ch) return;

      editChannelId.value = ch.id;
      editChannelTitle.textContent = ch.title;
      editGroupName.value = ch.group_name || "General";
      editMaxVideos.value = ch.max_videos || 200;

      editModal.style.display = "flex";
    };
  });

  // Delete channel
  document.querySelectorAll("[data-action='delete-ch']").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      const title = btn.dataset.title;
      if (!confirm(`Are you sure you want to remove channel '${title}'?\nAll stored videos and watch records for this channel will be permanently deleted.`)) {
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

// Add channel form submission
addChannelForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const inputVal = channelInput.value.trim();
  if (!inputVal) return;

  addChannelBtn.disabled = true;
  addChannelBtn.textContent = "Adding...";
  addChannelStatus.style.display = "block";
  addChannelStatus.style.color = "var(--text-secondary)";
  addChannelStatus.textContent = "Resolving channel on YouTube...";

  try {
    const res = await fetch("/api/channels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        input: inputVal,
        group_name: groupInput.value.trim() || "General",
        max_videos: parseInt(maxVideosInput.value) || 200
      })
    });

    const data = await res.json();
    if (res.ok) {
      addChannelStatus.style.color = "var(--accent-green)";
      addChannelStatus.textContent = `Channel '${data.channel.title}' added! Syncing latest videos in background...`;
      channelInput.value = "";
      loadChannelsTable();
      setTimeout(() => {
        addChannelStatus.style.display = "none";
      }, 5000);
    } else {
      addChannelStatus.style.color = "var(--accent-red)";
      addChannelStatus.textContent = data.error || "Failed to add channel.";
    }
  } catch (err) {
    addChannelStatus.style.color = "var(--accent-red)";
    addChannelStatus.textContent = "Error: " + err.message;
  } finally {
    addChannelBtn.disabled = false;
    addChannelBtn.textContent = "+ Add Channel";
  }
});

// Edit modal actions
cancelEditBtn.addEventListener("click", () => {
  editModal.style.display = "none";
});

saveEditBtn.addEventListener("click", async () => {
  const id = editChannelId.value;
  const group = editGroupName.value.trim() || "General";
  const maxV = parseInt(editMaxVideos.value) || 200;

  saveEditBtn.disabled = true;
  saveEditBtn.textContent = "Saving...";

  try {
    const res = await fetch(`/api/channels/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        group_name: group,
        max_videos: maxV
      })
    });

    if (res.ok) {
      editModal.style.display = "none";
      loadChannelsTable();
    } else {
      const err = await res.json();
      alert(err.error || "Failed to update channel");
    }
  } catch (e) {
    alert("Error updating channel: " + e.message);
  } finally {
    saveEditBtn.disabled = false;
    saveEditBtn.textContent = "Save Changes";
  }
});

// Sync all channels button
syncAllChannelsBtn.addEventListener("click", async () => {
  try {
    syncAllChannelsBtn.disabled = true;
    syncAllChannelsBtn.textContent = "Syncing...";
    const res = await fetch("/api/sync", { method: "POST" });
    const data = await res.json();
    if (res.ok) {
      alert("Sync started for all channels!");
    } else {
      alert(data.error || data.message);
    }
  } catch (err) {
    alert("Error starting sync: " + err.message);
  } finally {
    syncAllChannelsBtn.disabled = false;
    syncAllChannelsBtn.textContent = "Sync All Channels";
  }
});

// Listen to sync updates to refresh table counts
window.addEventListener("sync-status-update", (e) => {
  const status = e.detail;
  if (!status.is_syncing && status.last_synced_at) {
    // Only refresh every once in a while if sync just finished
  }
});

// Initial load
loadChannelsTable();
