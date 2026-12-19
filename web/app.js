/**
 * NeedleDrop — Desktop & Web Studio Application Logic.
 * Includes launch splash screen, first-run setup wizard, batch inspect,
 * lyrics preview, download history, audio mini-player, and pywebview bridge.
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

const DEMO_LYRICS = `[00:08.20] Warm needle drops on midnight wax
[00:15.40] Static fades across the vinyl tracks
[00:22.80] Horizon glows in ember red
[00:30.10] Every chord kept just the way it's said
[00:38.50] No compressed shadows, no missing art
[00:46.20] Every bit preserved right from the start`;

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
      source_url: "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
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
  inputMode: "single",
  setupStep: 1,
  health: null,
  inspected: null,
  selectedIds: new Set(),
  jobs: new Map(),
  history: [],
  settings: {
    default_format: "flac",
    bitrate: "auto",
    embed_cover: true,
    embed_lyrics: true,
    save_lrc_file: false,
    output_template: "{artists} - {title}",
    download_dir: "",
    setup_completed: false,
  },
};

const params = new URLSearchParams(window.location.search);
const holdSplash = params.get("splash") === "hold";
const forceSetup = params.get("setup") === "1";

// Elements
const els = {
  splash: document.getElementById("splash-screen"),
  splashFill: document.getElementById("splash-progress-fill"),
  splashSteps: [...document.querySelectorAll("#splash-checklist li")],

  navDownloader: document.getElementById("nav-downloader"),
  navHistory: document.getElementById("nav-history"),
  historyCount: document.getElementById("history-count"),
  viewDownloader: document.getElementById("view-downloader"),
  viewHistory: document.getElementById("view-history"),

  engineStatus: document.getElementById("engine-status"),
  engineStatusText: document.getElementById("engine-status-text"),

  inspectForm: document.getElementById("inspect-form"),
  modeSingleBtn: document.getElementById("mode-single-btn"),
  modeBatchBtn: document.getElementById("mode-batch-btn"),
  singleInputGroup: document.getElementById("single-input-group"),
  batchInputGroup: document.getElementById("batch-input-group"),
  batchUrls: document.getElementById("batch-urls"),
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
  openSetupLink: document.getElementById("open-setup-link"),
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
  toggleLyricsBtn: document.getElementById("toggle-lyrics-btn"),
  tagEditorPanel: document.getElementById("tag-editor-panel"),
  tagTitle: document.getElementById("tag-title"),
  tagArtist: document.getElementById("tag-artist"),
  tagAlbum: document.getElementById("tag-album"),
  tagYear: document.getElementById("tag-year"),
  tagTrack: document.getElementById("tag-track"),
  tagGenre: document.getElementById("tag-genre"),
  applyTagsBtn: document.getElementById("apply-tags-btn"),

  lyricsPanel: document.getElementById("lyrics-panel"),
  lyricsStatus: document.getElementById("lyrics-status"),
  lyricsContent: document.getElementById("lyrics-content"),
  saveLrcInline: document.getElementById("save-lrc-inline"),

  tracklistPanel: document.getElementById("tracklist-panel"),
  selectAllTracks: document.getElementById("select-all-tracks"),
  tracklistCount: document.getElementById("tracklist-count"),
  tracklistSelectionInfo: document.getElementById("tracklist-selection-info"),
  tracklistItems: document.getElementById("tracklist-items"),

  queueSection: document.getElementById("queue-section"),
  queueList: document.getElementById("queue-list"),
  clearQueueBtn: document.getElementById("clear-queue-btn"),

  historyLibraryPath: document.getElementById("history-library-path"),
  openLibraryBtn: document.getElementById("open-library-btn"),
  clearHistoryBtn: document.getElementById("clear-history-btn"),
  historyEmpty: document.getElementById("history-empty"),
  historyList: document.getElementById("history-list"),
  historyGoDownloaderBtn: document.getElementById("history-go-downloader-btn"),

  miniPlayer: document.getElementById("mini-player"),
  mpCover: document.getElementById("mp-cover"),
  mpTitle: document.getElementById("mp-title"),
  mpArtist: document.getElementById("mp-artist"),
  mpFormat: document.getElementById("mp-format"),
  mpPlayBtn: document.getElementById("mp-play-btn"),
  mpTime: document.getElementById("mp-time"),
  mpDuration: document.getElementById("mp-duration"),
  mpSeek: document.getElementById("mp-seek"),
  mpCloseBtn: document.getElementById("mp-close-btn"),
  mpAudio: document.getElementById("mp-audio"),

  setupDialog: document.getElementById("setup-dialog"),
  setupStepLabel: document.getElementById("setup-step-label"),
  setupDots: [...document.querySelectorAll(".setup-dot")],
  setupPanes: [...document.querySelectorAll(".setup-pane")],
  setupBackBtn: document.getElementById("setup-back-btn"),
  setupSkipBtn: document.getElementById("setup-skip-btn"),
  setupNextBtn: document.getElementById("setup-next-btn"),
  setupFormat: document.getElementById("setup-format"),
  setupLibraryDir: document.getElementById("setup-library-dir"),
  setupBrowseBtn: document.getElementById("setup-browse-btn"),
  setupEmbedCover: document.getElementById("setup-embed-cover"),
  setupEmbedLyrics: document.getElementById("setup-embed-lyrics"),
  setupSaveLrc: document.getElementById("setup-save-lrc"),
  setupSummaryText: document.getElementById("setup-summary-text"),
  prereqSpotdlSub: document.getElementById("prereq-spotdl-sub"),
  prereqFfmpeg: document.getElementById("prereq-ffmpeg"),
  prereqFfmpegBadge: document.getElementById("prereq-ffmpeg-badge"),
  prereqFfmpegSub: document.getElementById("prereq-ffmpeg-sub"),

  settingsDialog: document.getElementById("settings-dialog"),
  settingsForm: document.getElementById("settings-form"),
  openSettingsBtn: document.getElementById("open-settings-btn"),
  settingFormat: document.getElementById("setting-format"),
  settingBitrate: document.getElementById("setting-bitrate"),
  settingLibraryDir: document.getElementById("setting-library-dir"),
  settingBrowseBtn: document.getElementById("setting-browse-btn"),
  settingTemplate: document.getElementById("setting-template"),
  settingEmbedCover: document.getElementById("setting-embed-cover"),
  settingEmbedLyrics: document.getElementById("setting-embed-lyrics"),
  settingSaveLrc: document.getElementById("setting-save-lrc"),
  replaySplashBtn: document.getElementById("replay-splash-btn"),
  rerunSetupBtn: document.getElementById("rerun-setup-btn"),
  themeSystemLabel: document.getElementById("theme-system-label"),

  toast: document.getElementById("toast"),
};

/* -------------------------------------------------------------------------- */
/* Utilities                                                                  */
/* -------------------------------------------------------------------------- */
let toastTimer;
function showToast(message) {
  els.toast.textContent = message;
  els.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    els.toast.hidden = true;
  }, 3000);
}

function formatDuration(sec) {
  if (typeof sec !== "number" || Number.isNaN(sec)) return "0:00";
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

function desktopBridge() {
  return window.pywebview?.api || null;
}

async function pickFolder(targetInput) {
  const api = desktopBridge();
  if (api?.choose_download_folder) {
    const selected = await api.choose_download_folder();
    if (selected) {
      targetInput.value = selected;
      showToast("Music library folder updated");
    }
    return;
  }
  targetInput.focus();
  showToast("Enter your desired folder path (native picker active in desktop app).");
}

/* -------------------------------------------------------------------------- */
/* Splash Screen Sequencer                                                    */
/* -------------------------------------------------------------------------- */
function setSplashStep(stepIndex, percent) {
  els.splashFill.style.width = `${percent}%`;
  els.splashSteps.forEach((li, idx) => {
    if (idx < stepIndex) li.dataset.state = "done";
    else if (idx === stepIndex) li.dataset.state = "active";
    else li.dataset.state = "pending";
  });
}

async function runSplashSequence(healthPromise) {
  els.splash.classList.remove("is-leaving");
  els.splash.hidden = false;
  setSplashStep(0, 18);

  await new Promise((r) => setTimeout(r, 220));
  setSplashStep(1, 46);
  const health = await healthPromise;

  await new Promise((r) => setTimeout(r, 240));
  setSplashStep(2, 74);

  await new Promise((r) => setTimeout(r, 220));
  setSplashStep(3, 94);

  await new Promise((r) => setTimeout(r, 200));
  setSplashStep(4, 100);

  if (!holdSplash) {
    await new Promise((r) => setTimeout(r, 180));
    els.splash.classList.add("is-leaving");
  }
  return health;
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
  colorSchemeMeta.content = choice === "light" || choice === "dark" ? choice : "light dark";
  if (persist) {
    try {
      if (choice === "system") localStorage.removeItem("color-scheme");
      else localStorage.setItem("color-scheme", choice);
    } catch {
      // Ignore locked storage
    }
  }
  syncThemeControls(choice);
}

function syncThemeControls(choice = getStoredTheme()) {
  const currentSys = systemMedia.matches ? "dark" : "light";
  els.themeSystemLabel.textContent = `System (${currentSys})`;
  const r1 = els.settingsForm.querySelector(`input[name="theme"][value="${choice}"]`);
  if (r1) r1.checked = true;
  const r2 = els.setupDialog.querySelector(`input[name="setup-theme"][value="${choice}"]`);
  if (r2) r2.checked = true;
}

window.addEventListener("storage", (e) => {
  if (e.key === "color-scheme") applyTheme(getStoredTheme(), false);
});
systemMedia.addEventListener("change", () => syncThemeControls());
syncThemeControls();

/* -------------------------------------------------------------------------- */
/* Native Dialog Progressive Enhancement (modern-web-guidance: dialog)        */
/* -------------------------------------------------------------------------- */
if (!("commandForElement" in HTMLButtonElement.prototype)) {
  els.openSettingsBtn.addEventListener("click", () => els.settingsDialog.showModal());
}

if (!("closedBy" in HTMLDialogElement.prototype)) {
  const outside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e, dialog); });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e, dialog)) dialog.close();
    });
  }
}

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === ",") {
    e.preventDefault();
    if (!els.settingsDialog.open) els.settingsDialog.showModal();
  }
});

/* -------------------------------------------------------------------------- */
/* Workspace Views (Downloader vs Library & History)                          */
/* -------------------------------------------------------------------------- */
function switchView(name) {
  const isHistory = name === "history";
  els.viewDownloader.hidden = isHistory;
  els.viewHistory.hidden = !isHistory;
  els.navDownloader.classList.toggle("is-active", !isHistory);
  els.navHistory.classList.toggle("is-active", isHistory);
  if (isHistory) renderHistory();
}

els.navDownloader.addEventListener("click", () => switchView("downloader"));
els.navHistory.addEventListener("click", () => switchView("history"));
els.historyGoDownloaderBtn.addEventListener("click", () => switchView("downloader"));

/* -------------------------------------------------------------------------- */
/* Source Detection & Accessible Validation                                   */
/* -------------------------------------------------------------------------- */
function detectSource(raw) {
  const cleaned = raw.trim();
  if (!cleaned) return "idle";
  const uriMatch = cleaned.match(/^spotify:(track|album|playlist|artist):[A-Za-z0-9]+$/);
  if (uriMatch) return `spotify_${uriMatch[1]}`;
  try {
    const u = new URL(cleaned.includes("://") ? cleaned : `https://${cleaned}`);
    const host = u.hostname.toLowerCase();
    const path = u.pathname;
    if (host === "open.spotify.com" || host === "play.spotify.com") {
      const m = path.match(/^\/(?:intl-[a-z]{2}\/)?(track|album|playlist|artist)\/[A-Za-z0-9]+/);
      if (m) return `spotify_${m[1]}`;
    }
    if (["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"].includes(host)) {
      if (path.startsWith("/playlist") || (u.searchParams.has("list") && !path.startsWith("/watch") && !host.endsWith("youtu.be"))) {
        return "youtube_playlist";
      }
      if ((host.endsWith("youtu.be") && path.length > 1) || path.startsWith("/watch") || path.startsWith("/shorts/")) {
        return "youtube_video";
      }
    }
  } catch {
    // Plain query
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
  copy.querySelectorAll('[role="img"][aria-label]').forEach((n) => n.replaceWith(`${n.getAttribute("aria-label")}: `));
  return copy.textContent.replace(/\s+/g, " ").trim();
};

const announceError = (el) => {
  const error = document.getElementById(el.dataset.error);
  if (!error) return;
  const label = el.labels?.[0] ? `${spokenText(el.labels[0])}: ` : "";
  clearTimeout(announceTimer);
  announcer.textContent = "";
  announcedField = el;
  announceTimer = setTimeout(() => { announcer.textContent = label + spokenText(error); }, 500);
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
document.addEventListener("input", (e) => { if (e.target.hasAttribute?.("aria-invalid")) syncAria(e.target); });
document.addEventListener("invalid", (e) => {
  if (!CSS.supports("selector(:user-invalid)")) {
    e.target.classList.add("user-invalid-fallback");
    e.target.classList.remove("user-valid-fallback");
  }
  announced.add(e.target);
  syncAria(e.target);
}, true);

/* -------------------------------------------------------------------------- */
/* First-Run Setup / Installation Wizard                                      */
/* -------------------------------------------------------------------------- */
function renderSetupStep(step) {
  state.setupStep = step;
  const titles = [
    "Step 1 of 3 · Verifying bundled prerequisites",
    "Step 2 of 3 · Audio quality & library folder",
    "Step 3 of 3 · Appearance & ready to start",
  ];
  els.setupStepLabel.textContent = titles[step - 1];
  els.setupDots.forEach((dot) => dot.classList.toggle("is-active", Number(dot.dataset.dot) === step));
  els.setupPanes.forEach((pane) => { pane.hidden = Number(pane.dataset.pane) !== step; });
  els.setupBackBtn.hidden = step === 1;
  els.setupNextBtn.textContent = step === 3 ? "Start Using NeedleDrop" : "Continue";

  if (step === 3) {
    const fmt = els.setupFormat.value.toUpperCase();
    els.setupSummaryText.innerHTML = `Saving <strong>${fmt}</strong> audio to <code>${els.setupLibraryDir.value || "~/Music/NeedleDrop"}</code> with metadata intact.`;
  }
}

function openSetupWizard() {
  els.setupFormat.value = state.settings.default_format;
  els.setupLibraryDir.value = state.settings.download_dir || state.health?.download_dir || "~/Music/NeedleDrop";
  els.setupEmbedCover.checked = state.settings.embed_cover;
  els.setupEmbedLyrics.checked = state.settings.embed_lyrics;
  els.setupSaveLrc.checked = state.settings.save_lrc_file;
  syncThemeControls();
  renderSetupStep(1);
  if (!els.setupDialog.open) els.setupDialog.showModal();
}

async function persistSettings(nextSettings) {
  state.settings = nextSettings;
  els.formatSelect.value = nextSettings.default_format;
  els.settingFormat.value = nextSettings.default_format;
  els.settingBitrate.value = nextSettings.bitrate;
  els.settingTemplate.value = nextSettings.output_template;
  els.settingLibraryDir.value = nextSettings.download_dir;
  els.settingEmbedCover.checked = nextSettings.embed_cover;
  els.settingEmbedLyrics.checked = nextSettings.embed_lyrics;
  els.settingSaveLrc.checked = nextSettings.save_lrc_file;
  els.saveLrcInline.checked = nextSettings.save_lrc_file;
  els.historyLibraryPath.textContent = `Saved to ${nextSettings.download_dir || "~/Music/NeedleDrop"}`;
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
}

els.setupBackBtn.addEventListener("click", () => {
  if (state.setupStep > 1) renderSetupStep(state.setupStep - 1);
});

els.setupSkipBtn.addEventListener("click", async () => {
  els.setupDialog.close();
  await persistSettings({ ...state.settings, setup_completed: true });
});

els.setupNextBtn.addEventListener("click", async () => {
  if (state.setupStep < 3) {
    renderSetupStep(state.setupStep + 1);
    return;
  }
  const chosenTheme = els.setupDialog.querySelector('input[name="setup-theme"]:checked')?.value || "system";
  applyTheme(chosenTheme);
  els.setupDialog.close();
  await persistSettings({
    ...state.settings,
    default_format: els.setupFormat.value,
    download_dir: els.setupLibraryDir.value.trim(),
    embed_cover: els.setupEmbedCover.checked,
    embed_lyrics: els.setupEmbedLyrics.checked,
    save_lrc_file: els.setupSaveLrc.checked,
    setup_completed: true,
  });
  showToast("NeedleDrop is ready — drop a link to begin!");
});

els.setupBrowseBtn.addEventListener("click", () => pickFolder(els.setupLibraryDir));
els.settingBrowseBtn.addEventListener("click", () => pickFolder(els.settingLibraryDir));
els.openSetupLink.addEventListener("click", openSetupWizard);
els.rerunSetupBtn.addEventListener("click", () => {
  els.settingsDialog.close();
  openSetupWizard();
});
els.replaySplashBtn.addEventListener("click", () => {
  els.settingsDialog.close();
  runSplashSequence(Promise.resolve(state.health));
});

/* -------------------------------------------------------------------------- */
/* Settings Dialog Save                                                       */
/* -------------------------------------------------------------------------- */
els.settingsDialog.addEventListener("close", async () => {
  const action = els.settingsDialog.returnValue;
  els.settingsDialog.returnValue = "";
  if (action !== "save") {
    syncThemeControls();
    return;
  }
  const chosenTheme = els.settingsForm.querySelector('input[name="theme"]:checked')?.value || "system";
  applyTheme(chosenTheme);
  await persistSettings({
    ...state.settings,
    default_format: els.settingFormat.value,
    bitrate: els.settingBitrate.value,
    download_dir: els.settingLibraryDir.value.trim(),
    output_template: els.settingTemplate.value.trim() || "{artists} - {title}",
    embed_cover: els.settingEmbedCover.checked,
    embed_lyrics: els.settingEmbedLyrics.checked,
    save_lrc_file: els.settingSaveLrc.checked,
  });
  showToast("Settings saved");
});

/* -------------------------------------------------------------------------- */
/* Single / Batch Mode Toggle                                                 */
/* -------------------------------------------------------------------------- */
function setInputMode(mode) {
  state.inputMode = mode;
  const isBatch = mode === "batch";
  els.modeSingleBtn.classList.toggle("is-active", !isBatch);
  els.modeSingleBtn.setAttribute("aria-selected", String(!isBatch));
  els.modeBatchBtn.classList.toggle("is-active", isBatch);
  els.modeBatchBtn.setAttribute("aria-selected", String(isBatch));
  els.singleInputGroup.hidden = isBatch;
  els.batchInputGroup.hidden = !isBatch;
  els.inspectBtnLabel.textContent = isBatch ? "Inspect All Links" : "Inspect Link";
}

els.modeSingleBtn.addEventListener("click", () => setInputMode("single"));
els.modeBatchBtn.addEventListener("click", () => setInputMode("batch"));

/* -------------------------------------------------------------------------- */
/* Inspector, Tag Editor & Lyrics Preview                                     */
/* -------------------------------------------------------------------------- */
function updateInspectorFormatBadge() {
  const fmt = els.formatSelect.value;
  els.inspectorFormatBadge.textContent = FORMAT_LABELS[fmt] || fmt.toUpperCase();
}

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
  els.inspectorHeading.textContent = isMulti ? payload.collection_title || primary.title : primary.title;
  const artistText = primary.artists?.length ? primary.artists.join(", ") : "Unknown Artist";
  const yearText = primary.year ? ` · ${primary.year}` : "";
  const durText = !isMulti && primary.duration_sec ? ` · ${formatDuration(primary.duration_sec)}` : "";
  els.inspectorArtist.textContent = `${artistText}${yearText}${durText}`;

  els.checkCover.dataset.present = String(Boolean(primary.cover_url));
  els.checkIsrc.dataset.present = String(Boolean(primary.isrc));
  els.checkLyrics.dataset.present = String(Boolean(primary.lyrics_available));

  els.tagTitle.value = primary.title || "";
  els.tagArtist.value = artistText;
  els.tagAlbum.value = primary.album || "";
  els.tagYear.value = primary.year ?? "";
  els.tagTrack.value = primary.track_number ?? "";
  els.tagGenre.value = primary.genre || "";
  els.saveLrcInline.checked = state.settings.save_lrc_file;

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

  els.lyricsPanel.hidden = true;
  els.toggleLyricsBtn.setAttribute("aria-expanded", "false");
  els.inspectorSection.hidden = false;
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

els.toggleLyricsBtn.addEventListener("click", async () => {
  const isOpen = !els.lyricsPanel.hidden;
  if (isOpen) {
    els.lyricsPanel.hidden = true;
    els.toggleLyricsBtn.setAttribute("aria-expanded", "false");
    return;
  }
  els.lyricsPanel.hidden = false;
  els.toggleLyricsBtn.setAttribute("aria-expanded", "true");
  const primary = state.inspected?.tracks?.[0];
  if (!primary) return;

  if (state.isDemo) {
    els.lyricsStatus.textContent = "Synced LRC lyrics ready to embed (demo preview)";
    els.lyricsContent.textContent = DEMO_LYRICS;
    return;
  }

  els.lyricsStatus.textContent = "Looking up synchronized LRC lyrics…";
  els.lyricsContent.textContent = "";
  try {
    const res = await fetch("/api/lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: primary.title, artist: primary.artists?.[0] || "" }),
    });
    const data = await res.json();
    if (data.lyrics) {
      els.lyricsStatus.textContent = data.synced ? "Synced LRC lyrics found" : "Plain lyrics found";
      els.lyricsContent.textContent = data.lyrics;
    } else {
      els.lyricsStatus.textContent = "No lyrics found for this track.";
      els.lyricsContent.textContent = "NeedleDrop will skip lyrics embedding for this release.";
    }
  } catch {
    els.lyricsStatus.textContent = "Unable to look up lyrics right now.";
  }
});

/* -------------------------------------------------------------------------- */
/* Download Queue & History                                                   */
/* -------------------------------------------------------------------------- */
function updateHistoryBadge() {
  const n = state.history.length;
  els.historyCount.textContent = String(n);
  els.historyCount.hidden = n === 0;
}

function renderHistory() {
  updateHistoryBadge();
  const hasItems = state.history.length > 0;
  els.historyEmpty.hidden = hasItems;
  els.historyList.hidden = !hasItems;
  if (!hasItems) return;

  els.historyList.innerHTML = "";
  state.history.forEach((entry) => {
    const li = document.createElement("li");
    li.className = "history-item";

    const img = document.createElement("img");
    img.className = "history-cover";
    img.src = entry.cover_url || "/assets/demo-cover.jpg";
    img.alt = "";

    const info = document.createElement("div");
    info.className = "history-info";
    const name = document.createElement("div");
    name.className = "history-name";
    name.textContent = entry.title;
    const meta = document.createElement("div");
    meta.className = "history-meta";
    const artist = entry.artists?.length ? entry.artists.join(", ") : "Unknown Artist";
    const size = entry.file_size_bytes ? ` · ${formatBytes(entry.file_size_bytes)}` : "";
    meta.textContent = `${artist} · ${entry.format.toUpperCase()}${size}`;
    info.append(name, meta);

    const actions = document.createElement("div");
    actions.className = "history-item-actions";

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-secondary btn-sm";
    playBtn.textContent = "Preview";
    playBtn.addEventListener("click", () => openMiniPlayer(entry));
    actions.append(playBtn);

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "btn btn-ghost btn-sm";
    rmBtn.textContent = "Remove";
    rmBtn.addEventListener("click", async () => {
      state.history = state.history.filter((h) => h.id !== entry.id);
      renderHistory();
      if (!entry.demo) {
        fetch(`/api/history/${encodeURIComponent(entry.id)}`, { method: "DELETE" }).catch(() => {});
      }
    });
    actions.append(rmBtn);

    li.append(img, info, actions);
    els.historyList.append(li);
  });
}

function openMiniPlayer(entry) {
  els.miniPlayer.hidden = false;
  els.mpCover.src = entry.cover_url || "/assets/demo-cover.jpg";
  els.mpTitle.textContent = entry.title;
  els.mpArtist.textContent = entry.artists?.join(", ") || "Unknown Artist";
  els.mpFormat.textContent = (entry.format || "flac").toUpperCase();
  els.mpSeek.value = 0;
  els.mpTime.textContent = "0:00";
  els.mpDuration.textContent = entry.demo ? "4:08" : "0:00";
  if (entry.demo) {
    els.mpPlayBtn.textContent = "Demo";
    showToast("Demo preview — real downloaded tracks stream inline here.");
    return;
  }
  els.mpAudio.src = `/api/history/${encodeURIComponent(entry.id)}/audio`;
  els.mpAudio.play().catch(() => {});
  els.mpPlayBtn.textContent = "Pause";
}

els.mpPlayBtn.addEventListener("click", () => {
  if (!els.mpAudio.src) return;
  if (els.mpAudio.paused) {
    els.mpAudio.play().catch(() => {});
    els.mpPlayBtn.textContent = "Pause";
  } else {
    els.mpAudio.pause();
    els.mpPlayBtn.textContent = "Play";
  }
});

els.mpAudio.addEventListener("timeupdate", () => {
  if (!els.mpAudio.duration) return;
  els.mpSeek.value = String((els.mpAudio.currentTime / els.mpAudio.duration) * 100);
  els.mpTime.textContent = formatDuration(els.mpAudio.currentTime);
  els.mpDuration.textContent = formatDuration(els.mpAudio.duration);
});

els.mpSeek.addEventListener("input", () => {
  if (!els.mpAudio.duration) return;
  els.mpAudio.currentTime = (Number(els.mpSeek.value) / 100) * els.mpAudio.duration;
});

els.mpCloseBtn.addEventListener("click", () => {
  els.mpAudio.pause();
  els.miniPlayer.hidden = true;
});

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
    const actions = document.createElement("div");
    actions.className = "queue-actions";
    const a = document.createElement("a");
    a.href = `/api/files/${encodeURIComponent(job.job_id)}`;
    a.className = "btn btn-secondary btn-sm";
    a.textContent = "Save File";
    a.download = job.output_filename || "needledrop_track";
    actions.append(a);
    bottom.append(actions);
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
    { status: "converting", progress: 64, delay: 850 },
    { status: "tagging", progress: 88, delay: 1350 },
    {
      status: "completed",
      progress: 100,
      delay: 1850,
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
      if (step.status === "completed") {
        state.history.unshift({
          id: jobId,
          title: tracks.length > 1 ? `${tracks.length} tracks (${tracks[0].album})` : tracks[0].title,
          artists: tracks[0].artists,
          album: tracks[0].album,
          format: fmt,
          output_filename: outName,
          file_size_bytes: step.file_size_bytes,
          cover_url: tracks[0].cover_url,
          demo: true,
        });
        updateHistoryBadge();
        showToast("Demo download added to Library & History");
      }
    }, step.delay);
  });
}

function streamJob(jobId) {
  const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
  es.onmessage = async (event) => {
    try {
      const job = JSON.parse(event.data);
      state.jobs.set(jobId, job);
      renderQueueItem(job);
      if (job.status === "completed" || job.status === "error") {
        es.close();
        if (job.status === "completed") {
          showToast(`Saved ${job.output_filename || "track"}`);
          await fetchHistory();
        }
      }
    } catch {
      es.close();
    }
  };
  es.onerror = () => es.close();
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
  setInputMode("single");
  els.mediaUrl.value = DEMO_PAYLOAD.tracks[0].source_url;
  updateSourceChip();
  renderInspector(DEMO_PAYLOAD, true);
});

els.sampleSpotifyBtn.addEventListener("click", () => {
  setInputMode("single");
  els.mediaUrl.value = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT";
  updateSourceChip();
  els.mediaUrl.focus();
});

els.sampleYoutubeBtn.addEventListener("click", () => {
  setInputMode("single");
  els.mediaUrl.value = "https://music.youtube.com/watch?v=dQw4w9WgXcQ";
  updateSourceChip();
  els.mediaUrl.focus();
});

els.inspectForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  hideAlert();

  if (state.inputMode === "batch") {
    const urls = els.batchUrls.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!urls.length) {
      showAlert("Paste at least one Spotify or YouTube link per line.");
      return;
    }
    els.inspectBtn.disabled = true;
    els.inspectBtnLabel.textContent = "Inspecting Batch…";
    try {
      const res = await fetch("/api/inspect/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ urls }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Batch inspect failed.");
      const allTracks = (data.items || []).flatMap((item) => item.tracks || []);
      if (!allTracks.length) throw new Error("No valid tracks were found in those links.");
      renderInspector({
        source: data.items[0].source,
        collection_title: `Batch Queue (${allTracks.length} tracks)`,
        tracks: allTracks,
      }, false);
      if (data.errors?.length) {
        showAlert(`${data.errors.length} link(s) could not be inspected.`);
      }
    } catch (err) {
      showAlert(err.message || "Unable to inspect batch links.");
    } finally {
      els.inspectBtn.disabled = false;
      els.inspectBtnLabel.textContent = "Inspect All Links";
    }
    return;
  }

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
    if (!res.ok) throw new Error(data.detail || "Could not inspect that link.");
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
  if (!state.inspected?.tracks?.length) return;
  const primary = state.inspected.tracks[0];
  primary.title = els.tagTitle.value.trim() || primary.title;
  primary.artists = els.tagArtist.value.split(",").map((s) => s.trim()).filter(Boolean);
  primary.album = els.tagAlbum.value.trim();
  const yr = parseInt(els.tagYear.value, 10);
  primary.year = Number.isFinite(yr) ? yr : null;
  const trk = parseInt(els.tagTrack.value, 10);
  primary.track_number = Number.isFinite(trk) ? trk : null;
  primary.genre = els.tagGenre.value.trim();
  renderInspector(state.inspected, state.isDemo);
  els.tagEditorPanel.hidden = true;
  els.toggleEditorBtn.setAttribute("aria-expanded", "false");
  showToast("Metadata tags updated");
});

els.selectAllTracks.addEventListener("change", () => {
  if (!state.inspected) return;
  const checked = els.selectAllTracks.checked;
  state.selectedIds = checked ? new Set(state.inspected.tracks.map((t) => t.id)) : new Set();
  els.tracklistItems.querySelectorAll('input[type="checkbox"]').forEach((cb) => { cb.checked = checked; });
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
        save_lrc_file: els.saveLrcInline.checked,
        output_template: state.settings.output_template,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to queue download.");
    state.jobs.set(data.job_id, data);
    renderQueueItem(data);
    streamJob(data.job_id);
    showToast("Download queued");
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
  if (state.jobs.size === 0) els.queueSection.hidden = true;
});

els.openLibraryBtn.addEventListener("click", () => {
  const api = desktopBridge();
  const dir = state.settings.download_dir || state.health?.download_dir || "";
  if (api?.open_folder && dir) {
    api.open_folder(dir);
  } else {
    showToast(`Library folder: ${dir || "~/Music/NeedleDrop"}`);
  }
});

els.clearHistoryBtn.addEventListener("click", async () => {
  state.history = [];
  renderHistory();
  try {
    await fetch("/api/history", { method: "DELETE" });
  } catch {
    // Ignore
  }
  showToast("History cleared");
});

/* -------------------------------------------------------------------------- */
/* Bootstrap                                                                  */
/* -------------------------------------------------------------------------- */
async function fetchHistory() {
  try {
    const res = await fetch("/api/history");
    if (res.ok) {
      state.history = await res.json();
      updateHistoryBadge();
    }
  } catch {
    // Keep current list
  }
}

async function fetchHealth() {
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error("Health failed");
    return await res.json();
  } catch {
    return null;
  }
}

async function bootstrap() {
  const health = await runSplashSequence(fetchHealth());
  state.health = health;

  if (health) {
    const ffLabel =
      health.ffmpeg_source === "bundled"
        ? "Bundled FFmpeg"
        : health.ffmpeg_source === "system"
        ? "System FFmpeg"
        : "FFmpeg missing";
    els.engineStatus.dataset.state = health.ffmpeg_available ? "ready" : "demo";
    els.engineStatusText.textContent = `spotDL ${health.spotdl_version} · ${ffLabel}`;

    els.prereqSpotdlSub.textContent = `Version ${health.spotdl_version} · Spotify metadata & matching`;
    els.prereqFfmpeg.dataset.ok = String(Boolean(health.ffmpeg_available));
    els.prereqFfmpegBadge.textContent = health.ffmpeg_available
      ? health.ffmpeg_source === "bundled" ? "Bundled" : "Ready"
      : "Missing";
    els.prereqFfmpegSub.textContent = health.ffmpeg_available
      ? `${ffLabel} active for FLAC, WAV, OPUS, M4A & MP3`
      : "FFmpeg not found";
  } else {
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
      els.settingLibraryDir.value = saved.download_dir || health?.download_dir || "";
      els.settingEmbedCover.checked = saved.embed_cover;
      els.settingEmbedLyrics.checked = saved.embed_lyrics;
      els.settingSaveLrc.checked = saved.save_lrc_file;
      els.saveLrcInline.checked = saved.save_lrc_file;
      els.historyLibraryPath.textContent = `Saved to ${els.settingLibraryDir.value || "~/Music/NeedleDrop"}`;
    }
  } catch {
    // Use defaults
  }

  await fetchHistory();
  updateSourceChip();
  updateInspectorFormatBadge();

  if (forceSetup || (health && !state.settings.setup_completed && !holdSplash)) {
    openSetupWizard();
  }
}

bootstrap();
