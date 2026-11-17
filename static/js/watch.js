// Video context
const videoDataEl = document.getElementById("videoData");
const videoData = JSON.parse(videoDataEl.textContent || "{}");

// DOM Elements
const watchLaterBtn = document.getElementById("watchLaterToggleBtn");
const watchLaterText = document.getElementById("watchLaterText");
const watchedBtn = document.getElementById("watchedToggleBtn");
const watchedText = document.getElementById("watchedText");
const descContent = document.getElementById("descriptionContent");
const descToggleBtn = document.getElementById("descriptionToggleBtn");
const videoPublishDate = document.getElementById("videoPublishDate");
const descDateFull = document.getElementById("descDateFull");
const recSameChannelList = document.getElementById("recSameChannelList");
const recOtherChannelsList = document.getElementById("recOtherChannelsList");

let player = null;
let progressInterval = null;
let hasAutoMarkedWatched = false;

// Format duration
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

// Convert plain URLs to clickable links safely
function autolink(text) {
  if (!text) return "";
  const div = document.createElement("div");
  div.textContent = text;
  const escaped = div.innerHTML;
  const urlRegex = /(https?:\/\/[^\s<]+)/g;
  return escaped.replace(urlRegex, url => {
    return `<a href="${url}" target="_blank" rel="noopener noreferrer" style="color: var(--accent-blue); text-decoration: underline;">${url}</a>`;
  });
}

// Render dates
if (videoData.published_at) {
  const d = new Date(videoData.published_at);
  videoPublishDate.textContent = d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  descDateFull.textContent = `Published on ${d.toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}`;
}

// Render description
if (videoData.description) {
  descContent.innerHTML = autolink(videoData.description);
  // Show toggle button only if content is tall
  setTimeout(() => {
    if (descContent.scrollHeight > 100) {
      descToggleBtn.style.display = "inline-block";
    } else {
      descToggleBtn.style.display = "none";
      descContent.classList.remove("collapsed");
    }
  }, 100);
} else {
  descContent.textContent = "No description provided.";
  descToggleBtn.style.display = "none";
  descContent.classList.remove("collapsed");
}

descToggleBtn.addEventListener("click", () => {
  const isCollapsed = descContent.classList.contains("collapsed");
  if (isCollapsed) {
    descContent.classList.remove("collapsed");
    descToggleBtn.textContent = "Show less";
  } else {
    descContent.classList.add("collapsed");
    descToggleBtn.textContent = "Show more";
  }
});

// UI update functions
function updateWatchedUI(isWatched) {
  if (isWatched) {
    watchedBtn.classList.add("btn-primary");
    watchedText.textContent = "Watched \u2713";
  } else {
    watchedBtn.classList.remove("btn-primary");
    watchedText.textContent = "Mark Watched";
  }
}

function updateWatchLaterUI(inLater) {
  if (inLater) {
    watchLaterBtn.classList.add("btn-primary");
    watchLaterText.textContent = "Saved to Queue";
  } else {
    watchLaterBtn.classList.remove("btn-primary");
    watchLaterText.textContent = "Watch Later";
  }
}

updateWatchedUI(videoData.watched == 1);
updateWatchLaterUI(videoData.in_watch_later == 1);

// Watched button toggle
watchedBtn.addEventListener("click", async () => {
  const nextWatched = !(videoData.watched == 1);
  try {
    const res = await fetch(`/api/watch/${videoData.id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ watched: nextWatched })
    });
    if (res.ok) {
      videoData.watched = nextWatched ? 1 : 0;
      updateWatchedUI(nextWatched);
    }
  } catch (err) {
    console.error("Failed to update watched status:", err);
  }
});

// Watch Later button toggle
watchLaterBtn.addEventListener("click", async () => {
  const nextLater = !(videoData.in_watch_later == 1);
  const method = nextLater ? "POST" : "DELETE";
  try {
    const res = await fetch(`/api/watch-later/${videoData.id}`, { method });
    if (res.ok) {
      videoData.in_watch_later = nextLater ? 1 : 0;
      updateWatchLaterUI(nextLater);
    }
  } catch (err) {
    console.error("Failed to update watch later queue:", err);
  }
});

// Save progress to server
async function saveProgress(seconds, markWatched = false) {
  try {
    const payload = { progress_seconds: Math.floor(seconds) };
    if (markWatched) {
      payload.watched = true;
    }
    await fetch(`/api/watch/${videoData.id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (markWatched) {
      videoData.watched = 1;
      updateWatchedUI(true);
    }
  } catch (err) {
    console.error("Error saving video progress:", err);
  }
}

// ----------------- YOUTUBE IFRAME PLAYER API ----------------- //

if (videoData.embeddable) {
  // Load YouTube IFrame API asynchronously
  const tag = document.createElement("script");
  tag.src = "https://www.youtube.com/iframe_api";
  const firstScriptTag = document.getElementsByTagName("script")[0];
  firstScriptTag.parentNode.insertBefore(tag, firstScriptTag);

  window.onYouTubeIframeAPIReady = function() {
    let startSeconds = 0;
    // Resume from progress if not completely watched
    if (videoData.progress_seconds && videoData.progress_seconds > 0 && !videoData.watched) {
      startSeconds = videoData.progress_seconds;
    }

    player = new YT.Player("youtubePlayer", {
      videoId: videoData.id,
      playerVars: {
        autoplay: 1,
        rel: 0,
        modestbranding: 1,
        start: startSeconds,
        playsinline: 1
      },
      events: {
        onReady: onPlayerReady,
        onStateChange: onPlayerStateChange
      }
    });
  };
}

function onPlayerReady(event) {
  // If resume position was saved and not started via playerVars
  if (videoData.progress_seconds > 5 && !videoData.watched) {
    try {
      player.seekTo(videoData.progress_seconds, true);
    } catch (e) {}
  }
}

function onPlayerStateChange(event) {
  // Playing
  if (event.data === YT.PlayerState.PLAYING) {
    if (!progressInterval) {
      progressInterval = setInterval(checkAndSavePlayback, 5000);
    }
  } else {
    // Paused, Ended, or Buffering
    if (progressInterval) {
      clearInterval(progressInterval);
      progressInterval = null;
    }

    if (event.data === YT.PlayerState.PAUSED) {
      checkAndSavePlayback();
    } else if (event.data === YT.PlayerState.ENDED) {
      // Completed video: auto-mark watched
      saveProgress(player.getDuration() || 0, true);
    }
  }
}

function checkAndSavePlayback() {
  if (!player || typeof player.getCurrentTime !== "function") return;
  const current = player.getCurrentTime();
  const total = player.getDuration();

  if (total > 0 && (current / total) >= 0.90 && !hasAutoMarkedWatched) {
    hasAutoMarkedWatched = true;
    saveProgress(current, true);
  } else {
    saveProgress(current, false);
  }
}

// ----------------- SIDE RECOMMENDATIONS (ONLY FROM OUR CHANNELS) ----------------- //

async function loadRecommendations() {
  try {
    const res = await fetch(`/api/videos/${videoData.id}`);
    if (!res.ok) return;
    const data = await res.json();

    renderMiniVideoList(recSameChannelList, data.more_from_channel, "No other videos from this channel.");
    renderMiniVideoList(recOtherChannelsList, data.latest_from_my_channels, "No other videos from your channels.");
  } catch (err) {
    console.error("Failed to load recommendations:", err);
  }
}

function renderMiniVideoList(container, videos, emptyMessage) {
  container.innerHTML = "";
  if (!videos || videos.length === 0) {
    container.innerHTML = `<p style="color: var(--text-muted); font-size: 0.85rem;">${emptyMessage}</p>`;
    return;
  }

  const fragment = document.createDocumentFragment();
  videos.forEach(v => {
    const item = document.createElement("a");
    item.href = `/watch/${v.id}`;
    item.className = "mini-video-card";

    const badge = v.duration_seconds > 0 ? `<div class="duration-badge" style="font-size:0.65rem; padding:1px 4px;">${formatDuration(v.duration_seconds)}</div>` : "";

    item.innerHTML = `
      <div class="mini-thumb-wrapper">
        <img class="mini-thumb" src="${v.thumbnail || '/static/placeholder.svg'}" alt="${v.title}" loading="lazy">
        ${badge}
      </div>
      <div class="mini-meta">
        <h4 class="mini-title" title="${v.title}">${v.title}</h4>
        <div class="mini-channel">${v.channel_title}</div>
        ${v.watched ? '<div class="mini-date" style="color:var(--accent-green);">&#10003; Watched</div>' : ''}
      </div>
    `;

    fragment.appendChild(item);
  });

  container.appendChild(fragment);
}

// Start loading side recommendations
loadRecommendations();
