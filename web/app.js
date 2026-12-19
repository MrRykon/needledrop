/**
 * NeedleDrop — Client-side application logic.
 * Supports live FastAPI/spotDL backend mode and instant Demo Track preview mode.
 */

const FORMAT_LABELS = {
  flac: "FLAC · LOSSLESS",
  wav: "WAV · UNCOMPRESSED",
  opus: "OPUS · TRANSPARENT",
  m4a: "M4A · AAC",
  mp3: "MP3 · 320 KBPS",
};

const SOURCE_LABELS = {
  spotify_track: "Spotify · Track",
  spotify_album: "Spotify · Album",
  spotify_playlist: "Spotify · Playlist",
  spotify_artist: "Spotify · Artist",
  youtube_video: "YouTube · Video",
  youtube_playlist: "YouTube · Playlist",
  search: "Search",
};

const STAGE_LABELS = {
  queued: "Queued",
  fetching: "Fetching audio stream",
  converting: "FFmpeg lossless conversion",
  tagging: "Embedding cover art & metadata",
  completed: "Ready to save",
  error: "Failed",
};

const DEMO_PAYLOAD = {
  source: "spotify_album",
  collection_title: "Midnight Tape",
  tracks: [
    {
      id: "demo-01",
      title: "Analog Horizons",
      artists: ["Harborline"],
      album: "Midnight Tape",
      year: 2026,
      track_number: 1,
      genre: "Downtempo",
      duration_sec: 248,
      cover_url: "/assets/demo-cover.jpg",
      source: "spotify_album",
      source_url: "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
      isrc: "USND26000101",
      lyrics_available: true,
    },
    {
      id: "demo-02",
      title: "Amber Static (Tape Edit)",
      artists: ["Harborline"],
      album: "Midnight Tape",
      year: 2026,
      track_number: 2,
      genre: "Downtempo",
      duration_sec: 214,
      cover_url: "/assets/demo-cover.jpg",
      source: "spotify_album",
      source_url: "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQD",
      isrc: "USND26000102",
      lyrics_available: true,
    },
    {
      id: "demo-03",
      title: "Coastline at 3AM",
      artists: ["Harborline", "Sora Vale"],
      album: "Midnight Tape",
      year: 2026,
      track_number: 3,
      genre: "Ambient Electronic",
      duration_sec: 279,
      cover_url: "/assets/demo-cover.jpg",
      source: "spotify_album",
      source_url: "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQE",
      isrc: "USND26000103",
      lyrics_available: false,
    },
  ],
};

// State
const state = {
  isDemo: false,
  ffmpegAvailable: false,
  inspected: null,
  selectedIds: new Set(),
  jobs: new Map(),
  settings: {
    default_format: "flac",
    bitrate: "auto",
    embed_cover: true,
    embed_lyrics: true,
    output_template: "{artists} - {title}",
  },
};

// Elements
const els = {
  engineStatus: document.getElementById("engine-status"),
  engineStatusText: document.getElementById("engine-status-text"),
  inspectForm: document.getElementById("inspect-form"),
  mediaUrl: document.getElementById("media-url"),
  sourceChip: document.getElementById("source-chip"),
  pasteBtn: document.getElementById("paste-btn"),
  clearBtn: document.getElementById("clear-btn"),
  formatSelect: document.getElementById("format-select"),
  inspectBtn: document.getElementById("inspect-btn"),
  inspectBtnLabel: document.getElementById("inspect-btn-label"),
  demoBtn: document.getElementById("demo-btn"),
  sampleSpotifyBtn: document.getElementById("sample-spotify-btn"),
  sampleYoutubeBtn: document.getElementById("sample-youtube-btn"),
  apiAlert: document.getElementById("api-alert"),

  inspectorSection: document.getElementById("inspector-section"),
  inspectorCover: document.getElementById("inspector-cover"),
  inspectorSourceBadge: document.getElementById("inspector-source-badge"),
  inspectorFormatBadge: document.getElementById("inspector-format-badge"),
  inspectorHeading: document.getElementById("inspector-heading"),
  inspectorArtist: document.getElementById("inspector-artist"),
  checkCover: document.getElementById("check-cover"),
  checkIsrc: document.getElementById("check-isrc"),
  checkLyrics: document.getElementById("check-lyrics"),
  downloadBtn: document.getElementById("download-btn"),
  downloadBtnLabel: document.getElementById("download-btn-label"),
  toggleEditorBtn: document.getElementById("toggle-editor-btn"),
  tagEditorPanel: document.getElementById("tag-editor-panel"),
  tagTitle: document.getElementById("tag-title"),
  tagArtist: document.getElementById("tag-artist"),
  tagAlbum: document.getElementById("tag-album"),
  tagYear: document.getElementById("tag-year"),
  tagTrack: document.getElementById("tag-track"),
  tagGenre: document.getElementById("tag-genre"),
  applyTagsBtn: document.getElementById("apply-tags-btn"),

  tracklistPanel: document.getElementById("tracklist-panel"),
  selectAllTracks: document.getElementById("select-all-tracks"),
  tracklistCount: document.getElementById("tracklist-count"),
  tracklistSelectionInfo: document.getElementById("tracklist-selection-info"),
  tracklistItems: document.getElementById("tracklist-items"),

  queueSection: document.getElementById("queue-section"),
  queueList: document.getElementById("queue-list"),
  clearQueueBtn: document.getElementById("clear-queue-btn"),

  settingsDialog: document.getElementById("settings-dialog"),
  settingsForm: document.getElementById("settings-form"),
  openSettingsBtn: document.getElementById("open-settings-btn"),
  settingFormat: document.getElementById("setting-format"),
  settingBitrate: document.getElementById("setting-bitrate"),
  settingTemplate: document.getElementById("setting-template"),
  settingEmbedCover: document.getElementById("setting-embed-cover"),
  settingEmbedLyrics: document.getElementById("setting-embed-lyrics"),
  themeSystemLabel: document.getElementById("theme-system-label"),
};

/* -------------------------------------------------------------------------- */
/* Source Detection                                                           */
/* -------------------------------------------------------------------------- */
function detectSource(raw) {
  const cleaned = raw.trim();
  if (!cleaned) return "idle";

  const uriMatch = cleaned.match(/^spotify:(track|album|playlist|artist):[A-Za-z0-9]+$/);
  if (uriMatch) return `spotify_${uriMatch[1]}`;

  try {
    const withScheme = cleaned.includes("://") ? cleaned : `https://${cleaned}`;
    const u = new URL(withScheme);
    const host = u.hostname.toLowerCase();
    const path = u.pathname;

    if (host === "open.spotify.com" || host === "play.spotify.com") {
      const m = path.match(/^\/(?:intl-[a-z]{2}\/)?(track|album|playlist|artist)\/[A-Za-z0-9]+/);
      if (m) return `spotify_${m[1]}`;
    }
    if (
      ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"].includes(host)
    ) {
      if (path.startsWith("/playlist") || (u.searchParams.has("list") && !path.startsWith("/watch") && !host.endsWith("youtu.be"))) {
        return "youtube_playlist";
      }
      if ((host.endsWith("youtu.be") && path.length > 1) || path.startsWith("/watch") || path.startsWith("/shorts/")) {
        return "youtube_video";
      }
    }
  } catch {
    // Plain search query
  }
  return "search";
}

function updateSourceChip() {
  const val = els.mediaUrl.value;
  const src = detectSource(val);
  els.sourceChip.dataset.source = src;
  els.sourceChip.textContent = src === "idle" ? "Link" : (SOURCE_LABELS[src] || "Search");
  els.clearBtn.hidden = val.length === 0;
}

/* -------------------------------------------------------------------------- */
/* Theme Persistence (modern-web-guidance: dark-mode-toggle)                  */
/* -------------------------------------------------------------------------- */
const colorSchemeMeta = document.querySelector('meta[name="color-scheme"]');
const systemMedia = window.matchMedia("(prefers-color-scheme: dark)");

function getStoredTheme() {
  try {
    const v = localStorage.getItem("color-scheme");
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

function applyTheme(choice, persist = true) {
  const metaValue = choice === "light" || choice === "dark" ? choice : "light dark";
  colorSchemeMeta.content = metaValue;
  if (persist) {
    try {
      if (choice === "system") localStorage.removeItem("color-scheme");
      else localStorage.setItem("color-scheme", choice);
    } catch {
      // Ignore storage errors in locked-down browsers
    }
  }
  syncThemeControls(choice);
}

function syncThemeControls(choice = getStoredTheme()) {
  const currentSys = systemMedia.matches ? "dark" : "light";
  els.themeSystemLabel.textContent = `System (${currentSys})`;
  const radio = els.settingsForm.querySelector(`input[name="theme"][value="${choice}"]`);
  if (radio) radio.checked = true;
}

window.addEventListener("storage", (event) => {
  if (event.key === "color-scheme") {
    applyTheme(getStoredTheme(), false);
  }
});
systemMedia.addEventListener("change", () => syncThemeControls());
syncThemeControls();

/* -------------------------------------------------------------------------- */
/* Dialog Progressive Enhancement (modern-web-guidance: dialog)               */
/* -------------------------------------------------------------------------- */
if (!("commandForElement" in HTMLButtonElement.prototype)) {
  els.openSettingsBtn.addEventListener("click", () => {
    els.settingsDialog.showModal();
  });
}

if (!("closedBy" in HTMLDialogElement.prototype)) {
  const outside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (e) => {
      pressedOutside = outside(e, dialog);
    });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e, dialog)) dialog.close();
    });
  }
}

els.settingsDialog.addEventListener("close", async () => {
  const action = els.settingsDialog.returnValue;
  els.settingsDialog.returnValue = "";
  if (action !== "save") {
    syncThemeControls();
    return;
  }
  const chosenTheme = els.settingsForm.querySelector('input[name="theme"]:checked')?.value || "system";
  applyTheme(chosenTheme);

  const nextSettings = {
    default_format: els.settingFormat.value,
    bitrate: els.settingBitrate.value,
    output_template: els.settingTemplate.value.trim() || "{artists} - {title}",
    embed_cover: els.settingEmbedCover.checked,
    embed_lyrics: els.settingEmbedLyrics.checked,
  };
  state.settings = nextSettings;
  els.formatSelect.value = nextSettings.default_format;
  updateInspectorFormatBadge();

  try {
    await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(nextSettings),
    });
  } catch {
    // Keep local settings active
  }
});

/* -------------------------------------------------------------------------- */
/* Accessible Form Validation (modern-web-guidance)                           */
/* -------------------------------------------------------------------------- */
const linkError = (el, shown) => {
  const errorId = el.dataset.error;
  if (!errorId) return;
  const ids = (el.getAttribute("aria-describedby") || "")
    .split(/\s+/)
    .filter((id) => id && id !== errorId);
  if (shown) ids.push(errorId);
  if (ids.length) el.setAttribute("aria-describedby", ids.join(" "));
  else el.removeAttribute("aria-describedby");
};

const announcer = document.createElement("div");
announcer.setAttribute("aria-live", "polite");
announcer.classList.add("visually-hidden");
document.body.append(announcer);
let announceTimer;
let announcedField;

const spokenText = (node) => {
  const copy = node.cloneNode(true);
  copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
  copy.querySelectorAll('[role="img"][aria-label]').forEach((n) =>
    n.replaceWith(`${n.getAttribute("aria-label")}: `)
  );
  return copy.textContent.replace(/\s+/g, " ").trim();
};

const announceError = (el) => {
  const error = document.getElementById(el.dataset.error);
  if (!error) return;
  const label = el.labels?.[0] ? `${spokenText(el.labels[0])}: ` : "";
  clearTimeout(announceTimer);
  announcer.textContent = "";
  announcedField = el;
  announceTimer = setTimeout(() => {
    announcer.textContent = label + spokenText(error);
  }, 500);
};

const flagged = new WeakSet();
const announced = new WeakSet();
const syncAria = (el, announce = false) => {
  if (!el.matches?.("input, select, textarea")) return;
  const invalid = CSS.supports("selector(:user-invalid)")
    ? el.matches(":user-invalid")
    : el.classList.contains("user-invalid-fallback");
  if (invalid) {
    if (announce && !announced.has(el)) {
      announceError(el);
      announced.add(el);
    }
    el.setAttribute("aria-invalid", "true");
    linkError(el, true);
    flagged.add(el);
  } else if (flagged.has(el) || el.getAttribute("aria-invalid") !== "true") {
    el.setAttribute("aria-invalid", "false");
    linkError(el, false);
    flagged.delete(el);
    announced.delete(el);
    if (announcedField === el) {
      clearTimeout(announceTimer);
      announcer.textContent = "";
    }
  }
};

document.querySelectorAll("input, select, textarea").forEach((el) => syncAria(el));
document.addEventListener("blur", (e) => syncAria(e.target, true), true);
document.addEventListener("input", (e) => {
  if (e.target.hasAttribute?.("aria-invalid")) syncAria(e.target);
});
document.addEventListener("invalid", (e) => {
  if (!CSS.supports("selector(:user-invalid)")) {
    e.target.classList.add("user-invalid-fallback");
    e.target.classList.remove("user-valid-fallback");
  }
  announced.add(e.target);
  syncAria(e.target);
}, true);

/* -------------------------------------------------------------------------- */
/* Helpers                                                                    */
/* -------------------------------------------------------------------------- */
function formatDuration(sec) {
  if (typeof sec !== "number" || Number.isNaN(sec)) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatBytes(bytes) {
  if (!bytes) return "";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

function showAlert(msg) {
  els.apiAlert.textContent = msg;
  els.apiAlert.hidden = false;
}

function hideAlert() {
  els.apiAlert.hidden = true;
  els.apiAlert.textContent = "";
}

function updateInspectorFormatBadge() {
  const fmt = els.formatSelect.value;
  els.inspectorFormatBadge.textContent = FORMAT_LABELS[fmt] || fmt.toUpperCase();
}

/* -------------------------------------------------------------------------- */
/* Engine Health & Settings Bootstrap                                         */
/* -------------------------------------------------------------------------- */
async function bootstrap() {
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error("Health check failed");
    const data = await res.json();
    state.ffmpegAvailable = Boolean(data.ffmpeg_available);
    els.engineStatus.dataset.state = "ready";
    els.engineStatusText.textContent = data.ffmpeg_available
      ? `spotDL ${data.spotdl_version} · Ready`
      : `Engine ready (FFmpeg missing)`;
  } catch {
    els.engineStatus.dataset.state = "demo";
    els.engineStatusText.textContent = "Preview mode";
  }

  try {
    const sRes = await fetch("/api/settings");
    if (sRes.ok) {
      const saved = await sRes.json();
      state.settings = saved;
      els.formatSelect.value = saved.default_format;
      els.settingFormat.value = saved.default_format;
      els.settingBitrate.value = saved.bitrate;
      els.settingTemplate.value = saved.output_template;
      els.settingEmbedCover.checked = saved.embed_cover;
      els.settingEmbedLyrics.checked = saved.embed_lyrics;
    }
  } catch {
    // Use defaults
  }
  updateSourceChip();
  updateInspectorFormatBadge();
}

/* -------------------------------------------------------------------------- */
/* Inspector & Tag Editor                                                     */
/* -------------------------------------------------------------------------- */
function renderInspector(payload, isDemo = false) {
  state.isDemo = isDemo;
  state.inspected = structuredClone(payload);
  state.selectedIds = new Set(payload.tracks.map((t) => t.id));

  const primary = payload.tracks[0];
  if (!primary) return;

  els.inspectorCover.src = primary.cover_url || "/assets/demo-cover.jpg";
  els.inspectorCover.alt = `Cover artwork for ${payload.collection_title || primary.title}`;
  els.inspectorSourceBadge.textContent = (SOURCE_LABELS[payload.source] || "TRACK").toUpperCase();
  updateInspectorFormatBadge();

  const isMulti = payload.tracks.length > 1;
  els.inspectorHeading.textContent = isMulti
    ? payload.collection_title || primary.title
    : primary.title;
  const artistText = primary.artists?.length ? primary.artists.join(", ") : "Unknown Artist";
  const yearText = primary.year ? ` · ${primary.year}` : "";
  const durText = !isMulti && primary.duration_sec ? ` · ${formatDuration(primary.duration_sec)}` : "";
  els.inspectorArtist.textContent = `${artistText}${yearText}${durText}`;

  els.checkCover.dataset.present = String(Boolean(primary.cover_url));
  els.checkIsrc.dataset.present = String(Boolean(primary.isrc));
  els.checkLyrics.dataset.present = String(Boolean(primary.lyrics_available));

  // Populate tag editor with primary track
  els.tagTitle.value = primary.title || "";
  els.tagArtist.value = artistText;
  els.tagAlbum.value = primary.album || "";
  els.tagYear.value = primary.year ?? "";
  els.tagTrack.value = primary.track_number ?? "";
  els.tagGenre.value = primary.genre || "";

  // Render tracklist for multi-track collections
  if (isMulti) {
    els.tracklistPanel.hidden = false;
    els.tracklistItems.innerHTML = "";
    payload.tracks.forEach((track, idx) => {
      const li = document.createElement("li");
      li.className = "track-row";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = true;
      checkbox.setAttribute("aria-label", `Select ${track.title}`);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selectedIds.add(track.id);
        else state.selectedIds.delete(track.id);
        updateSelectionSummary();
      });

      const num = document.createElement("span");
      num.className = "track-num";
      num.textContent = String(track.track_number ?? idx + 1).padStart(2, "0");

      const info = document.createElement("div");
      info.className = "track-info";
      const name = document.createElement("div");
      name.className = "track-name";
      name.textContent = track.title;
      const sub = document.createElement("div");
      sub.className = "track-sub";
      sub.textContent = `${track.artists.join(", ")}${track.album ? ` · ${track.album}` : ""}`;
      info.append(name, sub);

      const dur = document.createElement("span");
      dur.className = "mono-meta";
      dur.textContent = formatDuration(track.duration_sec);

      li.append(checkbox, num, info, dur);
      els.tracklistItems.append(li);
    });
    updateSelectionSummary();
  } else {
    els.tracklistPanel.hidden = true;
    els.downloadBtnLabel.textContent = isDemo ? "Simulate Download" : "Download Lossless";
    els.downloadBtn.disabled = false;
  }

  els.inspectorSection.hidden = false;
  els.inspectorSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function updateSelectionSummary() {
  if (!state.inspected) return;
  const total = state.inspected.tracks.length;
  const selected = state.selectedIds.size;
  els.tracklistCount.textContent = `Select all (${total} tracks)`;
  els.tracklistSelectionInfo.textContent = `${selected} selected`;
  els.selectAllTracks.checked = selected === total && total > 0;
  els.selectAllTracks.indeterminate = selected > 0 && selected < total;
  els.downloadBtn.disabled = selected === 0;
  const noun = selected === 1 ? "Track" : "Tracks";
  els.downloadBtnLabel.textContent = state.isDemo
    ? `Simulate Download (${selected} ${noun})`
    : `Download ${selected} ${noun}`;
}

/* -------------------------------------------------------------------------- */
/* Download Queue                                                             */
/* -------------------------------------------------------------------------- */
function renderQueueItem(job) {
  els.queueSection.hidden = false;
  let li = document.getElementById(`job-${job.job_id}`);
  if (!li) {
    li = document.createElement("li");
    li.id = `job-${job.job_id}`;
    li.className = "queue-item";
    els.queueList.prepend(li);
  }
  li.dataset.status = job.status;
  li.innerHTML = "";

  const top = document.createElement("div");
  top.className = "queue-top";
  const title = document.createElement("span");
  title.className = "queue-title";
  title.textContent = job.current_track || "Audio download";
  const stage = document.createElement("span");
  stage.className = "queue-stage";
  stage.textContent = `${STAGE_LABELS[job.status] || job.status} · ${job.progress}%`;
  top.append(title, stage);

  const track = document.createElement("div");
  track.className = "progress-track";
  const fill = document.createElement("div");
  fill.className = "progress-fill";
  fill.style.width = `${job.progress}%`;
  track.append(fill);

  const bottom = document.createElement("div");
  bottom.className = "queue-bottom";
  const meta = document.createElement("span");
  meta.className = "mono-meta";
  if (job.status === "error") {
    meta.textContent = job.error || "Download failed";
  } else if (job.status === "completed") {
    const size = job.file_size_bytes ? ` · ${formatBytes(job.file_size_bytes)}` : "";
    meta.textContent = `${job.output_filename || "Completed"}${size}`;
  } else {
    meta.textContent = `${job.completed_tracks}/${job.total_tracks} tracks · ${els.formatSelect.value.toUpperCase()}`;
  }
  bottom.append(meta);

  if (job.status === "completed" && !job.demo) {
    const a = document.createElement("a");
    a.href = `/api/files/${encodeURIComponent(job.job_id)}`;
    a.className = "btn btn-secondary btn-sm";
    a.textContent = "Save File";
    a.download = job.output_filename || "needledrop_track";
    bottom.append(a);
  }

  li.append(top, track, bottom);
}

function runDemoDownload(tracks) {
  const jobId = `demo-${Date.now()}`;
  const fmt = els.formatSelect.value;
  const label = tracks.length > 1 ? `${tracks.length} tracks` : tracks[0].title;
  const outName =
    tracks.length > 1
      ? `NeedleDrop_${tracks.length}_tracks.zip`
      : `${tracks[0].artists.join(", ")} - ${tracks[0].title}.${fmt}`;

  const steps = [
    { status: "fetching", progress: 22, delay: 300 },
    { status: "converting", progress: 64, delay: 900 },
    { status: "tagging", progress: 88, delay: 1450 },
    {
      status: "completed",
      progress: 100,
      delay: 1950,
      completed_tracks: tracks.length,
      output_filename: outName,
      file_size_bytes: tracks.length * 29_400_000,
    },
  ];

  const base = {
    job_id: jobId,
    status: "queued",
    progress: 6,
    current_track: label,
    completed_tracks: 0,
    total_tracks: tracks.length,
    demo: true,
  };
  state.jobs.set(jobId, base);
  renderQueueItem(base);

  steps.forEach((step) => {
    setTimeout(() => {
      const next = { ...state.jobs.get(jobId), ...step, demo: true };
      state.jobs.set(jobId, next);
      renderQueueItem(next);
    }, step.delay);
  });
}

function streamJob(jobId) {
  const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
  es.onmessage = (event) => {
    try {
      const job = JSON.parse(event.data);
      state.jobs.set(jobId, job);
      renderQueueItem(job);
      if (job.status === "completed" || job.status === "error") {
        es.close();
      }
    } catch {
      es.close();
    }
  };
  es.onerror = () => {
    es.close();
  };
}

/* -------------------------------------------------------------------------- */
/* Event Wiring                                                               */
/* -------------------------------------------------------------------------- */
els.mediaUrl.addEventListener("input", () => {
  updateSourceChip();
  hideAlert();
});

els.formatSelect.addEventListener("change", updateInspectorFormatBadge);

els.pasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      els.mediaUrl.value = text.trim();
      updateSourceChip();
      els.mediaUrl.focus();
    }
  } catch {
    els.mediaUrl.focus();
  }
});

els.clearBtn.addEventListener("click", () => {
  els.mediaUrl.value = "";
  updateSourceChip();
  hideAlert();
  els.mediaUrl.focus();
});

els.demoBtn.addEventListener("click", () => {
  hideAlert();
  els.mediaUrl.value = DEMO_PAYLOAD.tracks[0].source_url;
  updateSourceChip();
  renderInspector(DEMO_PAYLOAD, true);
});

els.sampleSpotifyBtn.addEventListener("click", () => {
  els.mediaUrl.value = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT";
  updateSourceChip();
  els.mediaUrl.focus();
});

els.sampleYoutubeBtn.addEventListener("click", () => {
  els.mediaUrl.value = "https://music.youtube.com/watch?v=dQw4w9WgXcQ";
  updateSourceChip();
  els.mediaUrl.focus();
});

els.inspectForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  hideAlert();

  if (!els.mediaUrl.checkValidity()) {
    els.mediaUrl.focus();
    return;
  }

  const url = els.mediaUrl.value.trim();
  els.inspectBtn.disabled = true;
  els.inspectBtnLabel.textContent = "Inspecting…";

  try {
    const res = await fetch("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "Could not inspect that link.");
    }
    renderInspector(data, false);
  } catch (err) {
    showAlert(err.message || "Unable to reach the NeedleDrop engine. Click 'Try Demo Track' to preview.");
  } finally {
    els.inspectBtn.disabled = false;
    els.inspectBtnLabel.textContent = "Inspect Link";
  }
});

els.toggleEditorBtn.addEventListener("click", () => {
  const isOpen = !els.tagEditorPanel.hidden;
  els.tagEditorPanel.hidden = isOpen;
  els.toggleEditorBtn.setAttribute("aria-expanded", String(!isOpen));
});

els.applyTagsBtn.addEventListener("click", () => {
  if (!state.inspected || !state.inspected.tracks.length) return;
  const primary = state.inspected.tracks[0];
  primary.title = els.tagTitle.value.trim() || primary.title;
  primary.artists = els.tagArtist.value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  primary.album = els.tagAlbum.value.trim();
  const yr = parseInt(els.tagYear.value, 10);
  primary.year = Number.isFinite(yr) ? yr : null;
  const trk = parseInt(els.tagTrack.value, 10);
  primary.track_number = Number.isFinite(trk) ? trk : null;
  primary.genre = els.tagGenre.value.trim();

  renderInspector(state.inspected, state.isDemo);
  els.tagEditorPanel.hidden = true;
  els.toggleEditorBtn.setAttribute("aria-expanded", "false");
});

els.selectAllTracks.addEventListener("change", () => {
  if (!state.inspected) return;
  const checked = els.selectAllTracks.checked;
  state.selectedIds = checked
    ? new Set(state.inspected.tracks.map((t) => t.id))
    : new Set();
  els.tracklistItems.querySelectorAll('input[type="checkbox"]').forEach((cb) => {
    cb.checked = checked;
  });
  updateSelectionSummary();
});

els.downloadBtn.addEventListener("click", async () => {
  if (!state.inspected) return;
  const selectedTracks = state.inspected.tracks.filter((t) => state.selectedIds.has(t.id));
  if (!selectedTracks.length) return;

  if (state.isDemo) {
    runDemoDownload(selectedTracks);
    return;
  }

  hideAlert();
  try {
    const res = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tracks: selectedTracks,
        format: els.formatSelect.value,
        bitrate: state.settings.bitrate,
        embed_cover: state.settings.embed_cover,
        embed_lyrics: state.settings.embed_lyrics,
        output_template: state.settings.output_template,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to queue download.");
    state.jobs.set(data.job_id, data);
    renderQueueItem(data);
    streamJob(data.job_id);
  } catch (err) {
    showAlert(err.message || "Could not start download.");
  }
});

els.clearQueueBtn.addEventListener("click", () => {
  for (const [id, job] of state.jobs.entries()) {
    if (job.status === "completed" || job.status === "error") {
      state.jobs.delete(id);
      document.getElementById(`job-${id}`)?.remove();
    }
  }
  if (state.jobs.size === 0) {
    els.queueSection.hidden = true;
  }
});

bootstrap();
