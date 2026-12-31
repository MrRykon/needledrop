/**
 * NeedleDrop — Desktop & Web Studio Application Logic.
 * Includes launch splash screen, first-run setup wizard, batch inspect,
 * lyrics preview, download history, audio mini-player, and pywebview bridge.
 */

import { EQ_BANDS, EQ_PRESETS, StudioAudioEngine, VISUALIZER_PRESETS } from "./visualizer.js";
import { MIX_PRESETS, STEM_META, StemMixerController } from "./stems.js";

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
  paused: "Paused",
  completed: "Ready to save",
  cancelled: "Cancelled",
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
  activeView: "downloader",
  isDemo: false,
  inputMode: "single",
  setupStep: 1,
  health: null,
  inspected: null,
  activeTrackId: null,
  trackFilter: "",
  selectedIds: new Set(),
  jobs: new Map(),
  demoTimers: new Map(),
  history: [],
  historySearch: "",
  historyFormat: "all",
  historySort: "newest",
  currentPlayerEntryId: null,
  activePlayerEntry: null,
  playerQueue: [],
  playerIndex: -1,
  playerShuffle: false,
  playerRepeat: "off",
  playerSpeed: 1,
  demoPlaybackTimer: null,
  demoPlaying: false,
  demoElapsedSec: 0,
  demoDurationSec: 248,
  currentLyricsLines: [],
  lyricsBarOpen: false,
  folderLib: null,
  activeFolderFilter: "__all__",
  selectedFolderTracks: new Set(),
  selectedDupPaths: new Set(),
  cfSelectedTracks: new Set(),
  editingRelPath: "",
  editingTags: null,
  activeInspectHistoryEntry: null,
  sleepTimerId: null,
  sleepEndsAt: 0,
  sleepMinutes: 0,
  sleepSavedVol: null,
  stemsEngine: null,
  stemsProjects: [],
  stemsActiveProject: null,
  stemsJobTimer: null,
  stemsInstallTimer: null,
  stemsSourceMode: "library",
  stemsActivePreset: "all",
  settings: {
    default_format: "flac",
    bitrate: "auto",
    embed_cover: true,
    embed_lyrics: true,
    save_lrc_file: false,
    output_template: "{artists} - {title}",
    folder_structure: "artist_album",
    concurrent_downloads: 3,
    skip_existing: true,
    normalize_audio: false,
    enrich_musicbrainz: false,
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
  navFolders: document.getElementById("nav-folders"),
  navPlayer: document.getElementById("nav-player"),
  navStems: document.getElementById("nav-stems"),
  queueCount: document.getElementById("queue-count"),
  historyCount: document.getElementById("history-count"),
  foldersCount: document.getElementById("folders-count"),
  playerCount: document.getElementById("player-count"),
  stemsCount: document.getElementById("stems-count"),
  viewDownloader: document.getElementById("view-downloader"),
  viewHistory: document.getElementById("view-history"),
  viewFolders: document.getElementById("view-folders"),
  viewPlayer: document.getElementById("view-player"),
  viewStems: document.getElementById("view-stems"),
  historyManageFoldersBtn: document.getElementById("history-manage-folders-btn"),

  engineStatus: document.getElementById("engine-status"),
  engineStatusText: document.getElementById("engine-status-text"),
  openShortcutsBtn: document.getElementById("open-shortcuts-btn"),

  inspectForm: document.getElementById("inspect-form"),
  modeSingleBtn: document.getElementById("mode-single-btn"),
  modeBatchBtn: document.getElementById("mode-batch-btn"),
  singleInputGroup: document.getElementById("single-input-group"),
  batchInputGroup: document.getElementById("batch-input-group"),
  batchUrls: document.getElementById("batch-urls"),
  batchCount: document.getElementById("batch-count"),
  batchImportBtn: document.getElementById("batch-import-btn"),
  batchFileInput: document.getElementById("batch-file-input"),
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
  inspectorSizeBadge: document.getElementById("inspector-size-badge"),
  inspectorHeading: document.getElementById("inspector-heading"),
  inspectorArtist: document.getElementById("inspector-artist"),
  checkCover: document.getElementById("check-cover"),
  checkIsrc: document.getElementById("check-isrc"),
  checkLyrics: document.getElementById("check-lyrics"),
  downloadBtn: document.getElementById("download-btn"),
  downloadBtnLabel: document.getElementById("download-btn-label"),
  toggleEditorBtn: document.getElementById("toggle-editor-btn"),
  toggleLyricsBtn: document.getElementById("toggle-lyrics-btn"),
  collectionFolderRow: document.getElementById("collection-folder-row"),
  createCollectionFolder: document.getElementById("create-collection-folder"),
  createCollectionFolderLabel: document.getElementById("create-collection-folder-label"),
  collectionFolderName: document.getElementById("collection-folder-name"),
  tagEditorPanel: document.getElementById("tag-editor-panel"),
  tagEditingTarget: document.getElementById("tag-editing-target"),
  tagTitle: document.getElementById("tag-title"),
  tagArtist: document.getElementById("tag-artist"),
  tagAlbum: document.getElementById("tag-album"),
  tagYear: document.getElementById("tag-year"),
  tagTrack: document.getElementById("tag-track"),
  tagGenre: document.getElementById("tag-genre"),
  tagCoverUrl: document.getElementById("tag-cover-url"),
  enrichMbBtn: document.getElementById("enrich-mb-btn"),
  applyBatchTagsBtn: document.getElementById("apply-batch-tags-btn"),
  applyTagsBtn: document.getElementById("apply-tags-btn"),

  lyricsPanel: document.getElementById("lyrics-panel"),
  lyricsStatus: document.getElementById("lyrics-status"),
  lyricsContent: document.getElementById("lyrics-content"),
  saveLrcInline: document.getElementById("save-lrc-inline"),

  tracklistPanel: document.getElementById("tracklist-panel"),
  selectAllTracks: document.getElementById("select-all-tracks"),
  tracklistCount: document.getElementById("tracklist-count"),
  tracklistFilter: document.getElementById("tracklist-filter"),
  tracklistSelectionInfo: document.getElementById("tracklist-selection-info"),
  tracklistDuration: document.getElementById("tracklist-duration"),
  tracklistItems: document.getElementById("tracklist-items"),

  queueSection: document.getElementById("queue-section"),
  queueList: document.getElementById("queue-list"),
  pauseAllBtn: document.getElementById("pause-all-btn"),
  resumeAllBtn: document.getElementById("resume-all-btn"),
  clearQueueBtn: document.getElementById("clear-queue-btn"),

  historyLibraryPath: document.getElementById("history-library-path"),
  exportM3uBtn: document.getElementById("export-m3u-btn"),
  openLibraryBtn: document.getElementById("open-library-btn"),
  clearHistoryBtn: document.getElementById("clear-history-btn"),
  historyStats: document.getElementById("history-stats"),
  statTotalTracks: document.getElementById("stat-total-tracks"),
  statTotalSize: document.getElementById("stat-total-size"),
  statLosslessPct: document.getElementById("stat-lossless-pct"),
  statFormats: document.getElementById("stat-formats"),
  historyToolbar: document.getElementById("history-toolbar"),
  historySearch: document.getElementById("history-search"),
  formatFilterChips: [...document.querySelectorAll("[data-format-filter]")],
  historySort: document.getElementById("history-sort"),
  historyEmpty: document.getElementById("history-empty"),
  historyNoMatches: document.getElementById("history-no-matches"),
  resetHistoryFiltersBtn: document.getElementById("reset-history-filters-btn"),
  historyList: document.getElementById("history-list"),
  historyGoDownloaderBtn: document.getElementById("history-go-downloader-btn"),

  miniPlayer: document.getElementById("mini-player"),
  mpLyricsStrip: document.getElementById("mp-lyrics-strip"),
  mpLyricsLine: document.getElementById("mp-lyrics-line"),
  mpCover: document.getElementById("mp-cover"),
  mpTitle: document.getElementById("mp-title"),
  mpArtist: document.getElementById("mp-artist"),
  mpFormat: document.getElementById("mp-format"),
  mpQueuePos: document.getElementById("mp-queue-pos"),
  mpShuffleBtn: document.getElementById("mp-shuffle-btn"),
  mpPrevBtn: document.getElementById("mp-prev-btn"),
  mpPlayBtn: document.getElementById("mp-play-btn"),
  mpNextBtn: document.getElementById("mp-next-btn"),
  mpRepeatBtn: document.getElementById("mp-repeat-btn"),
  mpRepeatLabel: document.getElementById("mp-repeat-label"),
  mpSpeedBtn: document.getElementById("mp-speed-btn"),
  mpTime: document.getElementById("mp-time"),
  mpDuration: document.getElementById("mp-duration"),
  mpSeek: document.getElementById("mp-seek"),
  mpLyricsBtn: document.getElementById("mp-lyrics-btn"),
  mpMuteBtn: document.getElementById("mp-mute-btn"),
  mpVolume: document.getElementById("mp-volume"),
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
  setupFolderStructure: document.getElementById("setup-folder-structure"),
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
  settingFolderStructure: document.getElementById("setting-folder-structure"),
  settingConcurrency: document.getElementById("setting-concurrency"),
  settingTemplate: document.getElementById("setting-template"),
  tokenChips: [...document.querySelectorAll(".token-chip")],
  templatePreview: document.getElementById("template-preview"),
  settingEmbedCover: document.getElementById("setting-embed-cover"),
  settingEmbedLyrics: document.getElementById("setting-embed-lyrics"),
  settingSaveLrc: document.getElementById("setting-save-lrc"),
  settingSkipExisting: document.getElementById("setting-skip-existing"),
  settingNormalizeAudio: document.getElementById("setting-normalize-audio"),
  settingEnrichMusicbrainz: document.getElementById("setting-enrich-musicbrainz"),
  cacheStatusText: document.getElementById("cache-status-text"),
  cleanCacheBtn: document.getElementById("clean-cache-btn"),
  replaySplashBtn: document.getElementById("replay-splash-btn"),
  rerunSetupBtn: document.getElementById("rerun-setup-btn"),
  themeSystemLabel: document.getElementById("theme-system-label"),

  tagsDialog: document.getElementById("tags-dialog"),
  tagsCover: document.getElementById("tags-cover"),
  tagsTitle: document.getElementById("tags-title"),
  tagsArtist: document.getElementById("tags-artist"),
  tagsStatus: document.getElementById("tags-status"),
  tagsSpecs: document.getElementById("tags-specs"),
  tagsMetaGrid: document.getElementById("tags-meta-grid"),
  tagsLyricsWrap: document.getElementById("tags-lyrics-wrap"),
  tagsLyricsPre: document.getElementById("tags-lyrics-pre"),
  tagsEditBtn: document.getElementById("tags-edit-btn"),

  shortcutsDialog: document.getElementById("shortcuts-dialog"),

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
  document.querySelectorAll('button[command="show-modal"][commandfor]').forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.getAttribute("commandfor"));
      if (target && !target.open) target.showModal();
    });
  });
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

function debounce(fn, delayMs = 120) {
  let timer = null;
  return (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delayMs);
  };
}

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === ",") {
    e.preventDefault();
    if (!els.settingsDialog.open) els.settingsDialog.showModal();
    loadCacheStatus();
    return;
  }

  const tag = e.target?.tagName?.toLowerCase();
  const isTyping = tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable;
  const anyDialogOpen = Boolean(document.querySelector("dialog[open]"));
  if (isTyping || anyDialogOpen || e.metaKey || e.ctrlKey || e.altKey) return;

  const k = e.key.toLowerCase();
  const playerActive = !els.miniPlayer.hidden || state.activeView === "player";

  if (e.key === "/") {
    e.preventDefault();
    switchView("downloader");
    setInputMode("single");
    els.mediaUrl.focus();
  } else if (e.key === "1") {
    switchView("downloader");
  } else if (e.key === "2") {
    switchView("history");
  } else if (e.key === "3") {
    switchView("folders");
  } else if (e.key === "4") {
    switchView("player");
  } else if (e.key === "5") {
    switchView("stems");
  } else if (e.key === "?") {
    e.preventDefault();
    els.shortcutsDialog.showModal();
  } else if (state.activeView === "player" && k === "f") {
    e.preventDefault();
    toggleVisualizerFullscreen();
  } else if (state.activeView === "player" && k === "v") {
    e.preventDefault();
    cycleVisualizerPreset();
  } else if (e.key === " " && playerActive) {
    e.preventDefault();
    toggleMiniPlayerPlay();
  } else if (playerActive) {
    if (k === "n") stepMiniPlayer(1);
    else if (k === "p") stepMiniPlayer(-1);
    else if (k === "m") els.mpMuteBtn.click();
    else if (k === "l") els.mpLyricsBtn.click();
    else if (k === "s") toggleMiniPlayerShuffle();
    else if (k === "r") cycleMiniPlayerRepeat();
  }
});

/* -------------------------------------------------------------------------- */
/* Workspace Views (Downloader / Library / Folders / Player / Stem Studio)    */
/* -------------------------------------------------------------------------- */
function switchView(name) {
  state.activeView = name;
  const isDownloader = name === "downloader";
  const isHistory = name === "history";
  const isFolders = name === "folders";
  const isPlayer = name === "player";
  const isStems = name === "stems";
  els.viewDownloader.hidden = !isDownloader;
  els.viewHistory.hidden = !isHistory;
  els.viewFolders.hidden = !isFolders;
  if (els.viewPlayer) els.viewPlayer.hidden = !isPlayer;
  if (els.viewStems) els.viewStems.hidden = !isStems;

  els.navDownloader.classList.toggle("is-active", isDownloader);
  els.navHistory.classList.toggle("is-active", isHistory);
  els.navFolders.classList.toggle("is-active", isFolders);
  els.navPlayer?.classList.toggle("is-active", isPlayer);
  els.navStems?.classList.toggle("is-active", isStems);

  // Hide docked mini-player when viewing the full Music Player deck
  if (isPlayer) {
    els.miniPlayer.hidden = true;
    vizContentSkipped = false;
    syncFullPlayerHUD();
    loadFoldersLibrary();
    requestAnimationFrame(() => {
      studioEngine?.resize();
      startPlayerVisualizerIfVisible();
    });
  } else {
    stopPlayerVisualizer();
    if (state.activePlayerEntry) {
      els.miniPlayer.hidden = false;
    }
  }

  if (!isStems && typeof stemMixer !== "undefined" && stemMixer.playing) {
    stemMixer.pause();
  }
  if (isHistory) renderHistory();
  if (isFolders) loadFoldersLibrary();
  if (isStems) initStemStudioView();
}

els.navDownloader.addEventListener("click", () => switchView("downloader"));
els.navHistory.addEventListener("click", () => switchView("history"));
els.navFolders.addEventListener("click", () => switchView("folders"));
els.navPlayer?.addEventListener("click", () => switchView("player"));
els.navStems?.addEventListener("click", () => switchView("stems"));
els.historyGoDownloaderBtn.addEventListener("click", () => switchView("downloader"));
els.historyManageFoldersBtn?.addEventListener("click", () => switchView("folders"));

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
    const dir = els.setupLibraryDir.value || "~/Music/NeedleDrop";
    els.setupSummaryText.textContent = "";
    const strongFmt = document.createElement("strong");
    strongFmt.textContent = fmt;
    const codeDir = document.createElement("code");
    codeDir.textContent = dir;
    els.setupSummaryText.append("Saving ", strongFmt, " audio to ", codeDir, " with metadata intact.");
  }
}

function renderTemplateSample() {
  const baseDir = (els.settingLibraryDir.value.trim() || state.health?.download_dir || "~/Music/NeedleDrop").replace(/\/+$/, "");
  const struct = els.settingFolderStructure.value || "artist_album";
  const fmt = els.settingFormat.value || "flac";
  const tmpl = els.settingTemplate.value.trim() || "{artists} - {title}";
  const sample = {
    artists: "Harborline",
    artist: "Harborline",
    title: "Analog Horizons",
    album: "Midnight Tape",
    year: "2026",
    track_number: "01",
  };
  let stem = tmpl.replace(/\{(\w+)\}/g, (_, k) => (k in sample ? sample[k] : `{${k}}`));
  stem = stem.replace(/[<>:"/\\|?*]/g, "_").trim() || "Harborline - Analog Horizons";
  let subdir = "";
  if (struct === "artist") subdir = `/${sample.artist}`;
  else if (struct === "album") subdir = `/${sample.album}`;
  else if (struct === "artist_album") subdir = `/${sample.artist}/${sample.album}`;
  els.templatePreview.textContent = `${baseDir}${subdir}/${stem}.${fmt}`;
}

function openSetupWizard() {
  els.setupFormat.value = state.settings.default_format;
  els.setupLibraryDir.value = state.settings.download_dir || state.health?.download_dir || "~/Music/NeedleDrop";
  if (els.setupFolderStructure) {
    els.setupFolderStructure.value = state.settings.folder_structure || "artist_album";
  }
  els.setupEmbedCover.checked = state.settings.embed_cover;
  els.setupEmbedLyrics.checked = state.settings.embed_lyrics;
  els.setupSaveLrc.checked = state.settings.save_lrc_file;
  syncThemeControls();
  renderSetupStep(1);
  if (!els.setupDialog.open) els.setupDialog.showModal();
}

function applySettingsToControls(s, fallbackDir = "") {
  els.formatSelect.value = s.default_format;
  els.settingFormat.value = s.default_format;
  els.settingBitrate.value = s.bitrate;
  els.settingFolderStructure.value = s.folder_structure || "artist_album";
  if (els.settingConcurrency) {
    els.settingConcurrency.value = String(s.concurrent_downloads || 3);
  }
  els.settingTemplate.value = s.output_template || "{artists} - {title}";
  els.settingLibraryDir.value = s.download_dir || fallbackDir;
  els.settingEmbedCover.checked = Boolean(s.embed_cover);
  els.settingEmbedLyrics.checked = Boolean(s.embed_lyrics);
  els.settingSaveLrc.checked = Boolean(s.save_lrc_file);
  els.settingSkipExisting.checked = s.skip_existing !== false;
  els.settingNormalizeAudio.checked = Boolean(s.normalize_audio);
  els.settingEnrichMusicbrainz.checked = Boolean(s.enrich_musicbrainz);
  els.saveLrcInline.checked = Boolean(s.save_lrc_file);
  els.historyLibraryPath.textContent = `Saved to ${els.settingLibraryDir.value || "~/Music/NeedleDrop"}`;
  renderTemplateSample();
}

async function persistSettings(nextSettings) {
  state.settings = nextSettings;
  applySettingsToControls(nextSettings, state.health?.download_dir || "");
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
    folder_structure: els.setupFolderStructure?.value || state.settings.folder_structure || "artist_album",
    embed_cover: els.setupEmbedCover.checked,
    embed_lyrics: els.setupEmbedLyrics.checked,
    save_lrc_file: els.setupSaveLrc.checked,
    setup_completed: true,
  });
  showToast("NeedleDrop is ready — drop a link to begin!");
});

els.setupBrowseBtn.addEventListener("click", () => pickFolder(els.setupLibraryDir));
els.settingBrowseBtn.addEventListener("click", async () => {
  await pickFolder(els.settingLibraryDir);
  renderTemplateSample();
});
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
/* Settings Dialog Save & Live Template Preview                               */
/* -------------------------------------------------------------------------- */
els.tokenChips.forEach((chip) => {
  chip.addEventListener("click", () => {
    const token = chip.dataset.token || "";
    const input = els.settingTemplate;
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    input.value = `${input.value.slice(0, start)}${token}${input.value.slice(end)}`;
    input.focus();
    const pos = start + token.length;
    input.setSelectionRange(pos, pos);
    renderTemplateSample();
  });
});

[els.settingTemplate, els.settingLibraryDir, els.settingFolderStructure, els.settingFormat].forEach((el) => {
  el.addEventListener("input", renderTemplateSample);
  el.addEventListener("change", renderTemplateSample);
});

async function loadCacheStatus() {
  if (!els.cacheStatusText) return;
  els.cacheStatusText.textContent = "Checking temporary cache…";
  try {
    const res = await fetch("/api/maintenance/status");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const size = data.cache_bytes ? formatBytes(data.cache_bytes) : "0 KB";
    els.cacheStatusText.textContent = `${data.cache_files} temp file${data.cache_files === 1 ? "" : "s"} · ${size}`;
  } catch {
    els.cacheStatusText.textContent = "Temporary cache status unavailable";
  }
}

if (els.openSettingsBtn) {
  els.openSettingsBtn.addEventListener("click", () => loadCacheStatus());
}

if (els.cleanCacheBtn) {
  els.cleanCacheBtn.addEventListener("click", async () => {
    els.cleanCacheBtn.disabled = true;
    try {
      const res = await fetch("/api/maintenance/clean-cache", { method: "POST" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const freed = data.freed_bytes ? formatBytes(data.freed_bytes) : "0 KB";
      showToast(`Cleaned ${data.removed_files} temp file${data.removed_files === 1 ? "" : "s"} (${freed} freed)`);
      await loadCacheStatus();
    } catch {
      showToast("Could not clean temporary cache.");
    } finally {
      els.cleanCacheBtn.disabled = false;
    }
  });
}

els.settingsDialog.addEventListener("close", async () => {
  const action = els.settingsDialog.returnValue;
  els.settingsDialog.returnValue = "";
  if (action !== "save") {
    syncThemeControls();
    applySettingsToControls(state.settings, state.health?.download_dir || "");
    return;
  }
  const chosenTheme = els.settingsForm.querySelector('input[name="theme"]:checked')?.value || "system";
  applyTheme(chosenTheme);
  await persistSettings({
    ...state.settings,
    default_format: els.settingFormat.value,
    bitrate: els.settingBitrate.value,
    folder_structure: els.settingFolderStructure.value,
    concurrent_downloads: Number(els.settingConcurrency?.value || 3),
    download_dir: els.settingLibraryDir.value.trim(),
    output_template: els.settingTemplate.value.trim() || "{artists} - {title}",
    embed_cover: els.settingEmbedCover.checked,
    embed_lyrics: els.settingEmbedLyrics.checked,
    save_lrc_file: els.settingSaveLrc.checked,
    skip_existing: els.settingSkipExisting.checked,
    normalize_audio: els.settingNormalizeAudio.checked,
    enrich_musicbrainz: els.settingEnrichMusicbrainz.checked,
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
  updateEstimatedSizeBadge();
}

function estimateTotalBytes(tracks, format, bitrate) {
  const totalSec = tracks.reduce((sum, t) => sum + (Number(t.duration_sec) || 210), 0);
  if (format === "wav") return totalSec * 176400; // 16-bit 44.1kHz stereo
  if (format === "flac") return totalSec * 112500; // ~900 kbps avg lossless
  const kbpsMap = { opus: 160, m4a: 256, mp3: 320 };
  let kbps = kbpsMap[format] || 256;
  const parsed = parseInt(String(bitrate || "").replace(/\D/g, ""), 10);
  if (bitrate && bitrate !== "auto" && Number.isFinite(parsed) && parsed > 0) {
    kbps = parsed;
  }
  return totalSec * ((kbps * 1000) / 8);
}

function updateEstimatedSizeBadge() {
  if (!state.inspected?.tracks?.length) {
    els.inspectorSizeBadge.textContent = "~0 MB EST.";
    return;
  }
  const selected = state.inspected.tracks.filter((t) => state.selectedIds.has(t.id));
  const target = selected.length ? selected : [state.inspected.tracks[0]];
  const bytes = estimateTotalBytes(target, els.formatSelect.value, state.settings.bitrate);
  els.inspectorSizeBadge.textContent = `~${formatBytes(bytes) || "0 KB"} EST.`;
}

function getActiveTrack() {
  if (!state.inspected?.tracks?.length) return null;
  return (
    state.inspected.tracks.find((t) => t.id === state.activeTrackId) ||
    state.inspected.tracks[0]
  );
}

function populateTagEditorForTrack(track) {
  if (!track) return;
  const artistText = track.artists?.length ? track.artists.join(", ") : "Unknown Artist";
  const trackIdx = (state.inspected?.tracks?.indexOf(track) ?? 0) + 1;
  els.tagEditingTarget.textContent = `Track ${String(track.track_number ?? trackIdx).padStart(2, "0")}`;
  els.tagTitle.value = track.title || "";
  els.tagArtist.value = artistText;
  els.tagAlbum.value = track.album || "";
  els.tagYear.value = track.year ?? "";
  els.tagTrack.value = track.track_number ?? "";
  els.tagGenre.value = track.genre || "";
  els.tagCoverUrl.value = track.cover_url || "";

  els.inspectorCover.src = track.cover_url || "/assets/demo-cover.jpg";
  els.inspectorCover.alt = `Cover artwork for ${track.title}`;
  els.checkCover.dataset.present = String(Boolean(track.cover_url));
  els.checkIsrc.dataset.present = String(Boolean(track.isrc));
  els.checkLyrics.dataset.present = String(Boolean(track.lyrics_available));
  els.applyBatchTagsBtn.hidden = !(state.inspected?.tracks?.length > 1);
}

function renderTracklistRows() {
  if (!state.inspected?.tracks?.length) return;
  const q = state.trackFilter.trim().toLowerCase();
  els.tracklistItems.innerHTML = "";
  state.inspected.tracks.forEach((track, idx) => {
    const haystack = `${track.title} ${(track.artists || []).join(" ")} ${track.album || ""}`.toLowerCase();
    if (q && !haystack.includes(q)) return;

    const li = document.createElement("li");
    li.className = "track-row";
    li.classList.toggle("is-active", track.id === state.activeTrackId);

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = state.selectedIds.has(track.id);
    checkbox.setAttribute("aria-label", `Select ${track.title}`);
    checkbox.addEventListener("change", (e) => {
      e.stopPropagation();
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
    sub.textContent = `${(track.artists || []).join(", ")}${track.album ? ` · ${track.album}` : ""}`;
    info.append(name, sub);

    const dur = document.createElement("span");
    dur.className = "mono-meta";
    dur.textContent = formatDuration(track.duration_sec);

    li.addEventListener("click", (e) => {
      if (e.target === checkbox) return;
      state.activeTrackId = track.id;
      populateTagEditorForTrack(track);
      renderTracklistRows();
      if (!els.lyricsPanel.hidden) {
        loadLyricsForTrack(track);
      }
    });

    li.append(checkbox, num, info, dur);
    els.tracklistItems.append(li);
  });
}

function renderInspector(payload, isDemo = false) {
  state.isDemo = isDemo;
  state.inspected = structuredClone(payload);
  state.selectedIds = new Set(payload.tracks.map((t) => t.id));
  if (!payload.tracks.some((t) => t.id === state.activeTrackId)) {
    state.activeTrackId = payload.tracks[0]?.id || null;
  }

  const primary = payload.tracks[0];
  if (!primary) return;

  const isMulti = payload.tracks.length > 1;
  els.inspectorSourceBadge.textContent = (SOURCE_LABELS[payload.source] || "TRACK").toUpperCase();
  els.inspectorHeading.textContent = isMulti ? payload.collection_title || primary.title : primary.title;
  const artistText = primary.artists?.length ? primary.artists.join(", ") : "Unknown Artist";
  const yearText = primary.year ? ` · ${primary.year}` : "";
  const durText = !isMulti && primary.duration_sec ? ` · ${formatDuration(primary.duration_sec)}` : "";
  els.inspectorArtist.textContent = `${artistText}${yearText}${durText}`;
  els.saveLrcInline.checked = Boolean(state.settings.save_lrc_file);

  populateTagEditorForTrack(getActiveTrack());

  if (isMulti) {
    els.tracklistPanel.hidden = false;
    renderTracklistRows();
    updateSelectionSummary();
  } else {
    els.tracklistPanel.hidden = true;
    els.downloadBtnLabel.textContent = isDemo ? "Simulate Download" : "Download Lossless";
    els.downloadBtn.disabled = false;
  }

  const src = String(payload.source || "");
  const isAlbum = src.endsWith("_album");
  const isPlaylist = src.endsWith("_playlist");
  const showCollectionFolder = isMulti || isAlbum || isPlaylist;
  if (els.collectionFolderRow && els.createCollectionFolder && els.collectionFolderName) {
    if (showCollectionFolder) {
      els.collectionFolderRow.hidden = false;
      if (els.createCollectionFolderLabel) {
        els.createCollectionFolderLabel.textContent = isPlaylist
          ? "Save in playlist folder"
          : isAlbum
            ? "Save in album folder"
            : "Save in folder";
      }
      els.createCollectionFolder.checked = true;
      els.collectionFolderName.disabled = false;
      els.collectionFolderName.value = payload.collection_title || primary.album || primary.title || "";
    } else {
      els.collectionFolderRow.hidden = true;
      els.collectionFolderName.value = "";
    }
  }

  updateInspectorFormatBadge();
  els.lyricsPanel.hidden = true;
  els.toggleLyricsBtn.setAttribute("aria-expanded", "false");
  els.inspectorSection.hidden = false;
}

function updateSelectionSummary() {
  if (!state.inspected) return;
  const total = state.inspected.tracks.length;
  const selectedTracks = state.inspected.tracks.filter((t) => state.selectedIds.has(t.id));
  const selected = selectedTracks.length;
  const totalSec = selectedTracks.reduce((sum, t) => sum + (Number(t.duration_sec) || 0), 0);

  els.tracklistCount.textContent = `Select all (${total} tracks)`;
  els.tracklistSelectionInfo.textContent = `${selected} selected`;
  els.tracklistDuration.textContent = formatDuration(totalSec);
  els.selectAllTracks.checked = selected === total && total > 0;
  els.selectAllTracks.indeterminate = selected > 0 && selected < total;
  els.downloadBtn.disabled = selected === 0;
  const noun = selected === 1 ? "Track" : "Tracks";
  els.downloadBtnLabel.textContent = state.isDemo
    ? `Simulate Download (${selected} ${noun})`
    : `Download ${selected} ${noun}`;
  updateEstimatedSizeBadge();
}

async function loadLyricsForTrack(track) {
  if (!track) return;
  if (state.isDemo) {
    els.lyricsStatus.textContent = `Synced LRC lyrics ready for "${track.title}" (demo preview)`;
    els.lyricsContent.textContent = DEMO_LYRICS;
    return;
  }
  els.lyricsStatus.textContent = "Looking up synchronized LRC lyrics…";
  els.lyricsContent.textContent = "";
  try {
    const res = await fetch("/api/lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: track.title, artist: track.artists?.[0] || "" }),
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
  await loadLyricsForTrack(getActiveTrack());
});

/* -------------------------------------------------------------------------- */
/* Download Queue, Library Stats, Filtering & Embedded Tag Inspector          */
/* -------------------------------------------------------------------------- */
function formatEta(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds <= 0) return "";
  const s = Math.max(1, Math.round(seconds));
  if (s < 60) return `~${s}s left`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return rem ? `~${m}m ${rem}s left` : `~${m}m left`;
}

function updateQueueToolbar() {
  const jobs = [...state.jobs.values()];
  const hasActive = jobs.some((j) => ["queued", "fetching", "converting", "tagging"].includes(j.status));
  const hasPaused = jobs.some((j) => j.status === "paused");
  if (els.pauseAllBtn) els.pauseAllBtn.hidden = !hasActive;
  if (els.resumeAllBtn) els.resumeAllBtn.hidden = !hasPaused;
}

function updateQueueBadge() {
  const activeCount = [...state.jobs.values()].filter((j) =>
    ["queued", "fetching", "converting", "tagging"].includes(j.status)
  ).length;
  els.queueCount.textContent = String(activeCount);
  els.queueCount.hidden = activeCount === 0;
  updateQueueToolbar();
}

function updateHistoryBadge() {
  const n = state.history.length;
  els.historyCount.textContent = String(n);
  els.historyCount.hidden = n === 0;
}

function getFilteredHistory() {
  const q = state.historySearch.trim().toLowerCase();
  const fmt = state.historyFormat;
  let items = state.history.filter((entry) => {
    if (fmt !== "all" && (entry.format || "").toLowerCase() !== fmt) return false;
    if (!q) return true;
    const hay = `${entry.title || ""} ${(entry.artists || []).join(" ")} ${entry.album || ""}`.toLowerCase();
    return hay.includes(q);
  });

  if (state.historySort === "title") {
    items = [...items].sort((a, b) => (a.title || "").localeCompare(b.title || ""));
  } else if (state.historySort === "artist") {
    items = [...items].sort((a, b) =>
      ((a.artists && a.artists[0]) || "").localeCompare((b.artists && b.artists[0]) || "")
    );
  } else if (state.historySort === "size") {
    items = [...items].sort((a, b) => (b.file_size_bytes || 0) - (a.file_size_bytes || 0));
  }
  return items;
}

function renderHistoryStats() {
  const total = state.history.length;
  els.historyStats.hidden = total === 0;
  els.historyToolbar.hidden = total === 0;
  if (total === 0) return;

  const totalBytes = state.history.reduce((sum, e) => sum + (e.file_size_bytes || 0), 0);
  const losslessCount = state.history.filter((e) =>
    ["flac", "wav"].includes((e.format || "").toLowerCase())
  ).length;
  const uniqueFormats = [...new Set(state.history.map((e) => (e.format || "flac").toUpperCase()))];

  els.statTotalTracks.textContent = String(total);
  els.statTotalSize.textContent = formatBytes(totalBytes) || "0 KB";
  els.statLosslessPct.textContent = `${Math.round((losslessCount / total) * 100)}%`;
  els.statFormats.textContent = uniqueFormats.slice(0, 3).join(" · ") || "—";
}

function exportFilteredM3u() {
  const items = getFilteredHistory();
  if (!items.length) {
    showToast("No tracks to export.");
    return;
  }
  const lines = ["#EXTM3U"];
  items.forEach((e) => {
    const artist = e.artists?.length ? e.artists.join(", ") : "Unknown Artist";
    lines.push(`#EXTINF:-1,${artist} - ${e.title}`);
    lines.push(e.file_path || e.output_filename || `${artist} - ${e.title}.${e.format || "flac"}`);
  });
  const blob = new Blob([`${lines.join("\n")}\n`], { type: "audio/x-mpegurl;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "NeedleDrop-Library.m3u";
  document.body.append(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast(`Exported ${items.length} track(s) to NeedleDrop-Library.m3u`);
}

function renderHistory() {
  updateHistoryBadge();
  renderHistoryStats();

  const hasAny = state.history.length > 0;
  els.historyEmpty.hidden = hasAny;
  if (!hasAny) {
    els.historyNoMatches.hidden = true;
    els.historyList.hidden = true;
    return;
  }

  const filtered = getFilteredHistory();
  els.historyNoMatches.hidden = filtered.length > 0;
  els.historyList.hidden = filtered.length === 0;
  els.historyList.innerHTML = "";

  filtered.forEach((entry) => {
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
    const album = entry.album ? ` · ${entry.album}` : "";
    meta.textContent = `${artist}${album} · ${(entry.format || "flac").toUpperCase()}${size}`;
    info.append(name, meta);

    const actions = document.createElement("div");
    actions.className = "history-item-actions";

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-secondary btn-sm";
    playBtn.textContent = "Preview";
    playBtn.addEventListener("click", () => openMiniPlayer(entry));
    actions.append(playBtn);

    const tagsBtn = document.createElement("button");
    tagsBtn.type = "button";
    tagsBtn.className = "btn btn-ghost btn-sm";
    tagsBtn.textContent = "Inspect Tags";
    tagsBtn.addEventListener("click", () => openTagsInspector(entry));
    actions.append(tagsBtn);

    const bridge = desktopBridge();
    if (bridge?.reveal_file && entry.file_path) {
      const revealBtn = document.createElement("button");
      revealBtn.type = "button";
      revealBtn.className = "btn btn-ghost btn-sm";
      revealBtn.textContent = "Reveal";
      revealBtn.addEventListener("click", () => bridge.reveal_file(entry.file_path));
      actions.append(revealBtn);
    }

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

function renderTagDialogData(tags) {
  els.tagsSpecs.innerHTML = "";
  const specs = [
    tags.format ? tags.format.toUpperCase() : null,
    tags.sample_rate ? `${(tags.sample_rate / 1000).toFixed(1)} kHz` : null,
    tags.bits_per_sample ? `${tags.bits_per_sample}-bit` : null,
    tags.channels ? (tags.channels === 2 ? "Stereo" : tags.channels === 1 ? "Mono" : `${tags.channels} ch`) : null,
    tags.bitrate_kbps ? `${tags.bitrate_kbps} kbps` : null,
    tags.duration_sec ? formatDuration(tags.duration_sec) : null,
    tags.file_size_bytes ? formatBytes(tags.file_size_bytes) : null,
  ].filter(Boolean);

  specs.forEach((label, idx) => {
    const badge = document.createElement("span");
    badge.className = idx === 0 ? "badge-mono badge-accent" : "badge-mono";
    badge.textContent = label;
    els.tagsSpecs.append(badge);
  });

  els.tagsMetaGrid.innerHTML = "";
  const discLabel = tags.disc_number
    ? tags.total_discs ? `${tags.disc_number}/${tags.total_discs}` : String(tags.disc_number)
    : "—";
  const fields = [
    ["Title", tags.title || "—"],
    ["Artist", tags.artists?.join(", ") || "—"],
    ["Album Artist", tags.album_artist || "—"],
    ["Album", tags.album || "—"],
    ["Year", tags.year ? String(tags.year) : "—"],
    ["Track #", tags.track_number ? (tags.total_tracks ? `${tags.track_number}/${tags.total_tracks}` : String(tags.track_number)) : "—"],
    ["Disc #", discLabel],
    ["Genre", tags.genre || "—"],
    ["Label", tags.label || "—"],
    ["ISRC", tags.isrc || "—"],
    ["MusicBrainz ID", tags.musicbrainz_recording_id || "—"],
    ["Cover Art", tags.has_cover ? "Embedded" : "None"],
    ["Lyrics", tags.has_lyrics ? "Embedded" : "None"],
  ];
  fields.forEach(([k, v]) => {
    const wrap = document.createElement("div");
    wrap.className = "tags-meta-item";
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    dd.title = v;
    wrap.append(dt, dd);
    els.tagsMetaGrid.append(wrap);
  });

  if (tags.lyrics_preview) {
    els.tagsLyricsWrap.hidden = false;
    els.tagsLyricsPre.textContent = tags.lyrics_preview;
  } else {
    els.tagsLyricsWrap.hidden = true;
    els.tagsLyricsPre.textContent = "";
  }
}

async function openTagsInspector(entry) {
  state.activeInspectHistoryEntry = entry;
  els.tagsCover.src = entry.cover_url || "/assets/demo-cover.jpg";
  els.tagsTitle.textContent = entry.title || "Track";
  els.tagsArtist.textContent = entry.artists?.join(", ") || "Unknown Artist";
  els.tagsStatus.textContent = "Reading Mutagen headers…";
  els.tagsSpecs.innerHTML = "";
  els.tagsMetaGrid.innerHTML = "";
  els.tagsLyricsWrap.hidden = true;
  if (els.tagsEditBtn) {
    els.tagsEditBtn.hidden = true;
    els.tagsEditBtn.dataset.relPath = "";
  }
  if (!els.tagsDialog.open) els.tagsDialog.showModal();

  if (entry.demo) {
    els.tagsStatus.textContent = "Demo preview metadata (Vorbis / ID3v2.4 simulation)";
    renderTagDialogData({
      title: entry.title,
      artists: entry.artists || ["Harborline"],
      album: entry.album || "Midnight Tape",
      year: 2026,
      track_number: 1,
      genre: "Downtempo",
      isrc: "USND26000101",
      has_cover: true,
      has_lyrics: true,
      lyrics_preview: DEMO_LYRICS,
      format: entry.format || "flac",
      sample_rate: 44100,
      bits_per_sample: (entry.format || "flac") === "flac" || entry.format === "wav" ? 16 : null,
      channels: 2,
      bitrate_kbps: (entry.format || "flac") === "flac" ? 912 : 320,
      duration_sec: 248,
      file_size_bytes: entry.file_size_bytes || 29_400_000,
    });
    return;
  }

  try {
    const res = await fetch(`/api/history/${encodeURIComponent(entry.id)}/tags`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not inspect embedded tags.");
    els.tagsStatus.textContent = data.file_path || "Mutagen tags verified";
    renderTagDialogData(data);

    const rootDir = (state.folderLib?.base_dir || state.settings.download_dir || "").replace(/\\/g, "/").replace(/\/+$/, "");
    const filePath = (data.file_path || "").replace(/\\/g, "/");
    if (els.tagsEditBtn && rootDir && filePath.toLowerCase().startsWith(`${rootDir.toLowerCase()}/`)) {
      const rel = filePath.slice(rootDir.length + 1);
      if (rel) {
        els.tagsEditBtn.dataset.relPath = rel;
        els.tagsEditBtn.hidden = false;
      }
    }
  } catch (err) {
    els.tagsStatus.textContent = err.message || "Tags unavailable for this file.";
  }
}

/* -------------------------------------------------------------------------- */
/* Upgraded Mini-Player (Sliders, Prev/Next, Mute/Volume & Synced Lyrics)     */
/* -------------------------------------------------------------------------- */
function syncSliderVisual(slider) {
  slider.style.setProperty("--attr-min", slider.min || 0);
  slider.style.setProperty("--attr-max", slider.max || 100);
  slider.style.setProperty("--control-value", slider.value);
}

function parseLrc(text) {
  if (!text) return [];
  const lines = [];
  const re = /\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]\s*(.*)/;
  text.split(/\r?\n/).forEach((raw) => {
    const m = raw.match(re);
    if (!m) return;
    const min = parseInt(m[1], 10);
    const sec = parseInt(m[2], 10);
    const frac = m[3] ? parseInt(m[3].padEnd(3, "0"), 10) / 1000 : 0;
    const content = m[4].trim();
    if (content) lines.push({ time: min * 60 + sec + frac, text: content });
  });
  return lines.sort((a, b) => a.time - b.time);
}

function updateSyncedLyricDisplay(elapsedSec) {
  let active = "No timestamped lyrics for this track";
  let activeIdx = -1;
  if (state.currentLyricsLines.length) {
    activeIdx = 0;
    active = state.currentLyricsLines[0].text;
    for (let i = 0; i < state.currentLyricsLines.length; i++) {
      if (elapsedSec >= state.currentLyricsLines[i].time) {
        active = state.currentLyricsLines[i].text;
        activeIdx = i;
      } else {
        break;
      }
    }
  }
  if (els.mpLyricsStrip && !els.mpLyricsStrip.hidden) {
    els.mpLyricsLine.textContent = active;
  }
  if (typeof updateFullPlayerLyrics === "function") {
    updateFullPlayerLyrics(active, activeIdx);
  }
}

function stopDemoPlayback() {
  if (state.demoPlaybackTimer) {
    clearInterval(state.demoPlaybackTimer);
    state.demoPlaybackTimer = null;
  }
  state.demoPlaying = false;
  els.miniPlayer.classList.remove("is-playing");
  if (typeof studioEngine !== "undefined" && studioEngine) {
    studioEngine.setPlaying(false);
  }
  if (typeof syncFullPlayerPlayState === "function") {
    syncFullPlayerPlayState(false);
  }
}

function startDemoPlayback() {
  stopDemoPlayback();
  state.demoPlaying = true;
  els.miniPlayer.classList.add("is-playing");
  els.mpPlayBtn.textContent = "Pause";
  if (typeof studioEngine !== "undefined" && studioEngine) {
    studioEngine.setDemoMode(true);
    studioEngine.setPlaying(true);
    startPlayerVisualizerIfVisible();
  }
  if (typeof syncFullPlayerPlayState === "function") {
    syncFullPlayerPlayState(true);
  }
  state.demoPlaybackTimer = setInterval(() => {
    state.demoElapsedSec += 0.5;
    if (state.demoElapsedSec >= state.demoDurationSec) {
      state.demoElapsedSec = 0;
    }
    const pct = (state.demoElapsedSec / state.demoDurationSec) * 100;
    els.mpSeek.value = String(pct);
    syncSliderVisual(els.mpSeek);
    els.mpTime.textContent = formatDuration(state.demoElapsedSec);
    els.mpDuration.textContent = formatDuration(state.demoDurationSec);
    if (typeof syncFullPlayerTime === "function") {
      syncFullPlayerTime(state.demoElapsedSec, state.demoDurationSec);
    }
    updateSyncedLyricDisplay(state.demoElapsedSec);
  }, 500);
}

async function fetchLyricsForMiniPlayer(entry) {
  if (entry.demo) {
    state.currentLyricsLines = parseLrc(DEMO_LYRICS);
    if (typeof renderFullPlayerLyricsList === "function") renderFullPlayerLyricsList();
    updateSyncedLyricDisplay(state.demoElapsedSec);
    return;
  }
  state.currentLyricsLines = [];
  if (els.mpLyricsLine) els.mpLyricsLine.textContent = "Looking up synced lyrics…";
  if (typeof renderFullPlayerLyricsList === "function") renderFullPlayerLyricsList("Looking up synced lyrics…");
  try {
    const res = await fetch("/api/lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: entry.title, artist: entry.artists?.[0] || "" }),
    });
    const data = await res.json();
    state.currentLyricsLines = data.synced ? parseLrc(data.lyrics) : [];
    if (typeof renderFullPlayerLyricsList === "function") renderFullPlayerLyricsList();
    updateSyncedLyricDisplay(els.mpAudio.currentTime || 0);
  } catch {
    state.currentLyricsLines = [];
    if (typeof renderFullPlayerLyricsList === "function") renderFullPlayerLyricsList();
    updateSyncedLyricDisplay(0);
  }
}

const SPEED_STEPS = [1, 1.25, 1.5, 0.75];

function updateMiniPlayerQueueBadge() {
  const total = state.playerQueue.length;
  const show = total > 0 && state.playerIndex >= 0;
  const label = show ? `${state.playerIndex + 1} / ${total}` : "";
  if (els.mpQueuePos) {
    if (show) els.mpQueuePos.textContent = label;
    els.mpQueuePos.hidden = !show;
  }
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
}

function toggleMiniPlayerShuffle() {
  state.playerShuffle = !state.playerShuffle;
  if (els.mpShuffleBtn) {
    els.mpShuffleBtn.setAttribute("aria-pressed", String(state.playerShuffle));
  }
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
  showToast(state.playerShuffle ? "Shuffle on" : "Shuffle off");
}

function cycleMiniPlayerRepeat() {
  const order = ["off", "all", "one"];
  const next = order[(order.indexOf(state.playerRepeat) + 1) % order.length];
  state.playerRepeat = next;
  const labels = { off: "Off", all: "All", one: "One" };
  if (els.mpRepeatLabel) els.mpRepeatLabel.textContent = labels[next];
  if (els.mpRepeatBtn) {
    els.mpRepeatBtn.setAttribute("aria-pressed", String(next !== "off"));
    els.mpRepeatBtn.setAttribute("aria-label", `Repeat: ${labels[next]}`);
  }
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
  showToast(`Repeat: ${labels[next]}`);
}

function cycleMiniPlayerSpeed() {
  const idx = SPEED_STEPS.indexOf(state.playerSpeed);
  const next = SPEED_STEPS[(idx + 1) % SPEED_STEPS.length];
  state.playerSpeed = next;
  els.mpAudio.playbackRate = next;
  if (els.mpSpeedBtn) {
    els.mpSpeedBtn.textContent = `${next}×`;
    els.mpSpeedBtn.setAttribute("aria-label", `Playback speed ${next}x`);
  }
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
  showToast(`Playback speed: ${next}×`);
}

function getActivePlayerEntry() {
  return state.activePlayerEntry || state.history.find((h) => h.id === state.currentPlayerEntryId) || null;
}

function stepMiniPlayer(delta, fromEnded = false) {
  const queue = state.playerQueue.length ? state.playerQueue : state.history;
  if (!queue.length) return;
  if (fromEnded && state.playerRepeat === "one" && state.playerIndex >= 0 && queue[state.playerIndex]) {
    openMiniPlayer(queue[state.playerIndex], queue);
    return;
  }
  let idx = state.playerIndex;
  if (idx < 0 || idx >= queue.length) {
    idx = queue.findIndex((h) => h.id === state.currentPlayerEntryId);
  }
  let nextIdx;
  if (state.playerShuffle && queue.length > 1) {
    do {
      nextIdx = Math.floor(Math.random() * queue.length);
    } while (nextIdx === idx);
  } else if (idx === -1) {
    nextIdx = 0;
  } else {
    const candidate = idx + delta;
    if (fromEnded && state.playerRepeat === "off" && candidate >= queue.length) {
      els.mpPlayBtn.textContent = "Play";
      els.miniPlayer.classList.remove("is-playing");
      if (typeof syncFullPlayerPlayState === "function") syncFullPlayerPlayState(false);
      if (typeof studioEngine !== "undefined" && studioEngine) studioEngine.setPlaying(false);
      return;
    }
    nextIdx = (candidate + queue.length) % queue.length;
  }
  openMiniPlayer(queue[nextIdx], queue);
}

function openMiniPlayer(entry, queue = null) {
  if (typeof stemMixer !== "undefined" && stemMixer.playing) {
    stemMixer.pause();
  }
  stopDemoPlayback();
  els.mpAudio.pause();
  state.activePlayerEntry = entry;
  state.currentPlayerEntryId = entry.id;
  if (Array.isArray(queue) && queue.length) {
    state.playerQueue = queue;
  } else if (state.history.some((h) => h.id === entry.id)) {
    state.playerQueue = state.history;
  } else {
    state.playerQueue = [entry];
  }
  state.playerIndex = state.playerQueue.findIndex((h) => h.id === entry.id);
  if (state.playerIndex < 0) state.playerIndex = 0;
  updateMiniPlayerQueueBadge();

  if (state.activeView !== "player") {
    els.miniPlayer.hidden = false;
  }
  els.mpCover.onerror = () => {
    els.mpCover.onerror = null;
    els.mpCover.src = "/assets/demo-cover.jpg";
  };
  els.mpCover.src = entry.cover_url || "/assets/demo-cover.jpg";
  els.mpTitle.textContent = entry.title;
  els.mpArtist.textContent = entry.artists?.join(", ") || "Unknown Artist";
  els.mpFormat.textContent = (entry.format || "flac").toUpperCase();
  els.mpSeek.value = "0";
  syncSliderVisual(els.mpSeek);
  els.mpTime.textContent = "0:00";

  if (entry.demo) {
    state.demoElapsedSec = 0;
    state.demoDurationSec = 248;
    els.mpDuration.textContent = formatDuration(state.demoDurationSec);
    els.mpAudio.removeAttribute("src");
    fetchLyricsForMiniPlayer(entry);
    startDemoPlayback();
    if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
    showToast("Demo preview — playing simulated audio progress & synced lyrics.");
    return;
  }

  els.mpDuration.textContent = "0:00";
  els.mpAudio.src = entry.audio_url || `/api/history/${encodeURIComponent(entry.id)}/audio`;
  els.mpAudio.volume = Number(els.mpVolume.value) / 100;
  els.mpAudio.playbackRate = state.playerSpeed;
  if (typeof studioEngine !== "undefined" && studioEngine) {
    studioEngine.setDemoMode(false);
    studioEngine.setPlaying(true);
    startPlayerVisualizerIfVisible();
  }
  els.mpAudio.play().catch(() => {});
  els.mpPlayBtn.textContent = "Pause";
  els.miniPlayer.classList.add("is-playing");
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
  if (typeof syncFullPlayerPlayState === "function") syncFullPlayerPlayState(true);
  fetchLyricsForMiniPlayer(entry);
}

function toggleMiniPlayerPlay() {
  const entry = getActivePlayerEntry();
  if (!entry) return;
  if (entry.demo) {
    if (state.demoPlaying) {
      stopDemoPlayback();
      els.mpPlayBtn.textContent = "Play";
    } else {
      startDemoPlayback();
    }
    return;
  }
  if (!els.mpAudio.src) return;
  if (els.mpAudio.paused) {
    if (typeof stemMixer !== "undefined" && stemMixer.playing) stemMixer.pause();
    if (typeof studioEngine !== "undefined" && studioEngine) {
      studioEngine.setPlaying(true);
      startPlayerVisualizerIfVisible();
    }
    els.mpAudio.playbackRate = state.playerSpeed;
    els.mpAudio.play().catch(() => {});
    els.mpPlayBtn.textContent = "Pause";
    els.miniPlayer.classList.add("is-playing");
    if (typeof syncFullPlayerPlayState === "function") syncFullPlayerPlayState(true);
  } else {
    els.mpAudio.pause();
    els.mpPlayBtn.textContent = "Play";
    els.miniPlayer.classList.remove("is-playing");
    if (typeof studioEngine !== "undefined" && studioEngine) studioEngine.setPlaying(false);
    if (typeof syncFullPlayerPlayState === "function") syncFullPlayerPlayState(false);
  }
}

if (els.mpShuffleBtn) els.mpShuffleBtn.addEventListener("click", toggleMiniPlayerShuffle);
if (els.mpRepeatBtn) els.mpRepeatBtn.addEventListener("click", cycleMiniPlayerRepeat);
if (els.mpSpeedBtn) els.mpSpeedBtn.addEventListener("click", cycleMiniPlayerSpeed);
els.mpPlayBtn.addEventListener("click", toggleMiniPlayerPlay);
els.mpPrevBtn.addEventListener("click", () => stepMiniPlayer(-1));
els.mpNextBtn.addEventListener("click", () => stepMiniPlayer(1));

els.mpAudio.addEventListener("timeupdate", () => {
  if (!els.mpAudio.duration) return;
  els.mpSeek.value = String((els.mpAudio.currentTime / els.mpAudio.duration) * 100);
  syncSliderVisual(els.mpSeek);
  els.mpTime.textContent = formatDuration(els.mpAudio.currentTime);
  els.mpDuration.textContent = formatDuration(els.mpAudio.duration);
  if (typeof syncFullPlayerTime === "function") {
    syncFullPlayerTime(els.mpAudio.currentTime, els.mpAudio.duration);
  }
  updateSyncedLyricDisplay(els.mpAudio.currentTime);
});

els.mpAudio.addEventListener("ended", () => {
  stepMiniPlayer(1, true);
});

els.mpSeek.addEventListener("input", () => {
  syncSliderVisual(els.mpSeek);
  const entry = getActivePlayerEntry();
  if (entry?.demo) {
    state.demoElapsedSec = (Number(els.mpSeek.value) / 100) * state.demoDurationSec;
    els.mpTime.textContent = formatDuration(state.demoElapsedSec);
    if (typeof syncFullPlayerTime === "function") syncFullPlayerTime(state.demoElapsedSec, state.demoDurationSec);
    updateSyncedLyricDisplay(state.demoElapsedSec);
    return;
  }
  if (!els.mpAudio.duration) return;
  els.mpAudio.currentTime = (Number(els.mpSeek.value) / 100) * els.mpAudio.duration;
});

function loadStoredVolume() {
  try {
    const saved = localStorage.getItem("nd-volume");
    if (saved !== null) {
      const val = Math.min(100, Math.max(0, Number(saved)));
      if (Number.isFinite(val)) els.mpVolume.value = String(val);
    }
  } catch {
    // Ignore
  }
  syncSliderVisual(els.mpVolume);
  els.mpAudio.volume = Number(els.mpVolume.value) / 100;
}
loadStoredVolume();
syncSliderVisual(els.mpSeek);

els.mpVolume.addEventListener("input", () => {
  syncSliderVisual(els.mpVolume);
  const vol = Number(els.mpVolume.value) / 100;
  els.mpAudio.muted = vol === 0;
  els.mpAudio.volume = vol;
  if (typeof syncFullPlayerVolume === "function") syncFullPlayerVolume(els.mpVolume.value, els.mpAudio.muted);
  try {
    localStorage.setItem("nd-volume", els.mpVolume.value);
  } catch {
    // Ignore
  }
});

els.mpMuteBtn.addEventListener("click", () => {
  els.mpAudio.muted = !els.mpAudio.muted;
  els.mpMuteBtn.setAttribute("aria-pressed", String(els.mpAudio.muted));
  els.mpMuteBtn.style.opacity = els.mpAudio.muted ? "0.45" : "1";
  if (typeof syncFullPlayerVolume === "function") syncFullPlayerVolume(els.mpVolume.value, els.mpAudio.muted);
});

els.mpLyricsBtn.addEventListener("click", () => {
  state.lyricsBarOpen = !state.lyricsBarOpen;
  els.mpLyricsStrip.hidden = !state.lyricsBarOpen;
  els.mpLyricsBtn.setAttribute("aria-pressed", String(state.lyricsBarOpen));
  if (state.lyricsBarOpen) {
    const entry = getActivePlayerEntry();
    if (entry && !state.currentLyricsLines.length) fetchLyricsForMiniPlayer(entry);
    else updateSyncedLyricDisplay(entry?.demo ? state.demoElapsedSec : els.mpAudio.currentTime || 0);
  }
});

els.mpCloseBtn.addEventListener("click", () => {
  stopDemoPlayback();
  els.mpAudio.pause();
  state.activePlayerEntry = null;
  els.miniPlayer.hidden = true;
  if (typeof syncFullPlayerHUD === "function") syncFullPlayerHUD();
});

/* -------------------------------------------------------------------------- */
/* Download Queue Items (Cancel, Retry, Preview, Reveal & Tags)               */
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
  if (job.status === "error" || job.status === "cancelled") {
    meta.textContent = job.error || (job.status === "cancelled" ? "Cancelled by user" : "Download failed");
  } else if (job.status === "paused") {
    meta.textContent = `Paused · ${job.completed_tracks}/${job.total_tracks} tracks`;
  } else if (job.status === "completed") {
    const size = job.file_size_bytes ? ` · ${formatBytes(job.file_size_bytes)}` : "";
    const failedNote = job.failed_tracks > 0 ? ` · ${job.failed_tracks} failed` : "";
    meta.textContent = `${job.output_filename || "Completed"}${size}${failedNote}`;
  } else {
    const etaTxt = formatEta(job.eta_seconds);
    meta.textContent = `${job.completed_tracks}/${job.total_tracks} tracks · ${els.formatSelect.value.toUpperCase()}${etaTxt ? ` · ${etaTxt}` : ""}`;
  }
  bottom.append(meta);

  const actions = document.createElement("div");
  actions.className = "queue-actions";

  const isActive = ["queued", "fetching", "converting", "tagging"].includes(job.status);
  if (isActive) {
    const pauseBtn = document.createElement("button");
    pauseBtn.type = "button";
    pauseBtn.className = "btn btn-secondary btn-sm";
    pauseBtn.textContent = "Pause";
    pauseBtn.addEventListener("click", () => pauseJob(job));
    actions.append(pauseBtn);
  }

  if (job.status === "paused") {
    const resumeBtn = document.createElement("button");
    resumeBtn.type = "button";
    resumeBtn.className = "btn btn-primary btn-sm";
    resumeBtn.textContent = "Resume";
    resumeBtn.addEventListener("click", () => resumeJob(job));
    actions.append(resumeBtn);
  }

  if (isActive || job.status === "paused") {
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-ghost btn-sm";
    cancelBtn.textContent = "Cancel";
    cancelBtn.addEventListener("click", () => cancelJob(job));
    actions.append(cancelBtn);
  }

  if (job.status === "error" || job.status === "cancelled") {
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn btn-secondary btn-sm";
    retryBtn.textContent = "Retry";
    retryBtn.addEventListener("click", () => retryJob(job));
    actions.append(retryBtn);
  }

  if (job.status === "completed") {
    if (job.failed_tracks > 0 && !job.demo) {
      const retryFailedBtn = document.createElement("button");
      retryFailedBtn.type = "button";
      retryFailedBtn.className = "btn btn-secondary btn-sm";
      retryFailedBtn.textContent = `Retry Failed (${job.failed_tracks})`;
      retryFailedBtn.addEventListener("click", () => retryJob(job, true));
      actions.append(retryFailedBtn);
    }
    const histEntry = state.history.find((h) => h.id === job.job_id);
    if (histEntry) {
      const prevBtn = document.createElement("button");
      prevBtn.type = "button";
      prevBtn.className = "btn btn-secondary btn-sm";
      prevBtn.textContent = "Preview";
      prevBtn.addEventListener("click", () => openMiniPlayer(histEntry));
      actions.append(prevBtn);

      const tagsBtn = document.createElement("button");
      tagsBtn.type = "button";
      tagsBtn.className = "btn btn-ghost btn-sm";
      tagsBtn.textContent = "Tags";
      tagsBtn.addEventListener("click", () => openTagsInspector(histEntry));
      actions.append(tagsBtn);
    }

    const bridge = desktopBridge();
    if (bridge?.open_folder && job.download_dir) {
      const openDirBtn = document.createElement("button");
      openDirBtn.type = "button";
      openDirBtn.className = "btn btn-ghost btn-sm";
      openDirBtn.textContent = "Open Folder";
      openDirBtn.addEventListener("click", () => bridge.open_folder(job.download_dir));
      actions.append(openDirBtn);
    }
    if (bridge?.reveal_file && job.file_path) {
      const revealBtn = document.createElement("button");
      revealBtn.type = "button";
      revealBtn.className = "btn btn-ghost btn-sm";
      revealBtn.textContent = "Reveal";
      revealBtn.addEventListener("click", () => bridge.reveal_file(job.file_path));
      actions.append(revealBtn);
    }

    if (!job.demo) {
      const a = document.createElement("a");
      a.href = `/api/files/${encodeURIComponent(job.job_id)}`;
      a.className = "btn btn-secondary btn-sm";
      a.textContent = "Save File";
      a.download = job.output_filename || "needledrop_track";
      actions.append(a);
    }
  }

  if (actions.children.length > 0) bottom.append(actions);
  li.append(top, track, bottom);
  updateQueueBadge();
}

async function pauseJob(job) {
  if (job.demo) {
    const timers = state.demoTimers.get(job.job_id) || [];
    timers.forEach((t) => clearTimeout(t));
    state.demoTimers.delete(job.job_id);
    const next = { ...job, status: "paused", prevStatus: job.status };
    state.jobs.set(job.job_id, next);
    renderQueueItem(next);
    showToast("Demo download paused");
    return;
  }
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(job.job_id)}/pause`, { method: "POST" });
    if (res.ok) {
      const updated = await res.json();
      state.jobs.set(job.job_id, updated);
      renderQueueItem(updated);
      showToast("Download paused");
    }
  } catch {
    showToast("Could not pause job.");
  }
}

async function resumeJob(job) {
  if (job.demo) {
    const next = { ...job, status: job.prevStatus || "fetching" };
    state.jobs.set(job.job_id, next);
    renderQueueItem(next);
    scheduleDemoSteps(job.job_id, job.demoTracks || [], next.progress);
    showToast("Demo download resumed");
    return;
  }
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(job.job_id)}/resume`, { method: "POST" });
    if (res.ok) {
      const updated = await res.json();
      state.jobs.set(job.job_id, updated);
      renderQueueItem(updated);
      showToast("Download resumed");
    }
  } catch {
    showToast("Could not resume job.");
  }
}

async function cancelJob(job) {
  if (job.demo) {
    const timers = state.demoTimers.get(job.job_id) || [];
    timers.forEach((t) => clearTimeout(t));
    state.demoTimers.delete(job.job_id);
    const next = { ...job, status: "cancelled", error: "Cancelled by user" };
    state.jobs.set(job.job_id, next);
    renderQueueItem(next);
    showToast("Demo download cancelled");
    return;
  }
  try {
    const res = await fetch(`/api/jobs/${encodeURIComponent(job.job_id)}/cancel`, { method: "POST" });
    if (res.ok) {
      const updated = await res.json();
      state.jobs.set(job.job_id, updated);
      renderQueueItem(updated);
      showToast("Download cancelled");
    }
  } catch {
    showToast("Could not cancel job.");
  }
}

async function retryJob(job, failedOnly = false) {
  if (job.demo) {
    if (job.demoTracks?.length) runDemoDownload(job.demoTracks);
    return;
  }
  try {
    const query = failedOnly ? "?failed_only=true" : "";
    const res = await fetch(`/api/jobs/${encodeURIComponent(job.job_id)}/retry${query}`, { method: "POST" });
    if (res.ok) {
      const next = await res.json();
      state.jobs.set(next.job_id, next);
      renderQueueItem(next);
      streamJob(next.job_id);
      showToast(failedOnly ? "Retrying failed tracks…" : "Download retried");
    }
  } catch {
    showToast("Could not retry job.");
  }
}

function scheduleDemoSteps(jobId, tracks, fromProgress = 0) {
  const fmt = els.formatSelect.value;
  const outName =
    tracks.length > 1
      ? `NeedleDrop_${tracks.length}_tracks.zip`
      : `${tracks[0].artists.join(", ")} - ${tracks[0].title}.${fmt}`;
  const allSteps = [
    { status: "fetching", progress: 22, delay: 450 },
    { status: "converting", progress: 64, delay: 1150 },
    { status: "tagging", progress: 88, delay: 1750 },
    {
      status: "completed",
      progress: 100,
      delay: 2350,
      completed_tracks: tracks.length,
      output_filename: outName,
      file_size_bytes: Math.round(estimateTotalBytes(tracks, fmt, state.settings.bitrate)),
    },
  ];
  const remaining = allSteps.filter((s) => s.progress > fromProgress);
  const offset = remaining.length ? Math.max(0, remaining[0].delay - 400) : 0;
  const timers = [];
  remaining.forEach((step) => {
    const tid = setTimeout(() => {
      const current = state.jobs.get(jobId);
      if (!current || current.status === "cancelled" || current.status === "paused") return;
      const next = { ...current, ...step, demo: true, demoTracks: tracks };
      state.jobs.set(jobId, next);
      if (step.status === "completed") {
        state.demoTimers.delete(jobId);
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
      renderQueueItem(next);
    }, step.delay - offset);
    timers.push(tid);
  });
  state.demoTimers.set(jobId, timers);
}

function runDemoDownload(tracks) {
  const jobId = `demo-${Date.now()}`;
  const label = tracks.length > 1 ? `${tracks.length} tracks` : tracks[0].title;
  const base = {
    job_id: jobId,
    status: "queued",
    progress: 6,
    current_track: label,
    completed_tracks: 0,
    total_tracks: tracks.length,
    demo: true,
    demoTracks: tracks,
  };
  state.jobs.set(jobId, base);
  renderQueueItem(base);
  scheduleDemoSteps(jobId, tracks, 6);
}

function streamJob(jobId) {
  const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`);
  es.onmessage = async (event) => {
    try {
      const job = JSON.parse(event.data);
      state.jobs.set(jobId, job);
      if (job.status === "completed") {
        await fetchHistory();
      }
      renderQueueItem(job);
      if (job.status === "completed" || job.status === "cancelled" || job.status === "error") {
        es.close();
        if (job.status === "completed") {
          showToast(`Saved ${job.output_filename || "track"}`);
        }
      }
    } catch {
      es.close();
    }
  };
  es.onerror = () => es.close();
}

/* -------------------------------------------------------------------------- */
/* Event Wiring (Drag & Drop, Batch Import, Filters, Tags & Downloads)        */
/* -------------------------------------------------------------------------- */
function updateBatchCount() {
  const urls = els.batchUrls.value.split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith("#"));
  els.batchCount.textContent = `${urls.length} ${urls.length === 1 ? "link" : "links"}`;
}

function importUrlsFromText(raw) {
  const lines = raw
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter((s) => s && !s.startsWith("#"));
  if (!lines.length) {
    showToast("No links found in that file.");
    return;
  }
  setInputMode("batch");
  const existing = els.batchUrls.value.trim();
  els.batchUrls.value = existing ? `${existing}\n${lines.join("\n")}` : lines.join("\n");
  updateBatchCount();
  showToast(`Imported ${lines.length} ${lines.length === 1 ? "link" : "links"}`);
}

els.batchUrls.addEventListener("input", updateBatchCount);
els.batchImportBtn.addEventListener("click", () => els.batchFileInput.click());
els.batchFileInput.addEventListener("change", async () => {
  const file = els.batchFileInput.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    importUrlsFromText(text);
  } catch {
    showToast("Could not read that file.");
  } finally {
    els.batchFileInput.value = "";
  }
});

let dragDepth = 0;
els.inspectForm.addEventListener("dragenter", (e) => {
  e.preventDefault();
  dragDepth += 1;
  els.inspectForm.classList.add("is-dragover");
});
els.inspectForm.addEventListener("dragover", (e) => {
  e.preventDefault();
});
els.inspectForm.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) els.inspectForm.classList.remove("is-dragover");
});
els.inspectForm.addEventListener("drop", async (e) => {
  e.preventDefault();
  dragDepth = 0;
  els.inspectForm.classList.remove("is-dragover");
  hideAlert();

  const file = e.dataTransfer?.files?.[0];
  if (file) {
    try {
      const text = await file.text();
      importUrlsFromText(text);
    } catch {
      showToast("Could not read dropped file.");
    }
    return;
  }

  const droppedText = (e.dataTransfer?.getData("text/uri-list") || e.dataTransfer?.getData("text/plain") || "").trim();
  if (!droppedText) return;
  const lines = droppedText.split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith("#"));
  if (lines.length > 1) {
    importUrlsFromText(lines.join("\n"));
  } else if (lines.length === 1) {
    setInputMode("single");
    els.mediaUrl.value = lines[0];
    updateSourceChip();
    els.mediaUrl.focus();
    showToast("Link dropped — ready to inspect");
  }
});

els.mediaUrl.addEventListener("input", () => {
  updateSourceChip();
  hideAlert();
});
els.formatSelect.addEventListener("change", updateInspectorFormatBadge);
els.tracklistFilter.addEventListener("input", () => {
  state.trackFilter = els.tracklistFilter.value;
  renderTracklistRows();
});

els.historySearch.addEventListener("input", () => {
  state.historySearch = els.historySearch.value;
  renderHistory();
});

els.formatFilterChips.forEach((chip) => {
  chip.addEventListener("click", () => {
    const fmt = chip.dataset.formatFilter || "all";
    state.historyFormat = fmt;
    els.formatFilterChips.forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
    renderHistory();
  });
});

els.historySort.addEventListener("change", () => {
  state.historySort = els.historySort.value;
  renderHistory();
});

els.resetHistoryFiltersBtn.addEventListener("click", () => {
  state.historySearch = "";
  state.historyFormat = "all";
  state.historySort = "newest";
  els.historySearch.value = "";
  els.historySort.value = "newest";
  els.formatFilterChips.forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.formatFilter === "all")));
  renderHistory();
});

els.exportM3uBtn.addEventListener("click", exportFilteredM3u);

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
  state.activeTrackId = DEMO_PAYLOAD.tracks[0].id;
  state.trackFilter = "";
  els.tracklistFilter.value = "";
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
    const urls = els.batchUrls.value.split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith("#"));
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
      state.activeTrackId = allTracks[0].id;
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
    state.activeTrackId = data.tracks?.[0]?.id || null;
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
  if (!isOpen) populateTagEditorForTrack(getActiveTrack());
});

els.applyTagsBtn.addEventListener("click", () => {
  const target = getActiveTrack();
  if (!target) return;
  target.title = els.tagTitle.value.trim() || target.title;
  target.artists = els.tagArtist.value.split(",").map((s) => s.trim()).filter(Boolean);
  target.album = els.tagAlbum.value.trim();
  const yr = parseInt(els.tagYear.value, 10);
  target.year = Number.isFinite(yr) ? yr : null;
  const trk = parseInt(els.tagTrack.value, 10);
  target.track_number = Number.isFinite(trk) ? trk : null;
  target.genre = els.tagGenre.value.trim();
  target.cover_url = els.tagCoverUrl.value.trim() || target.cover_url;

  const isMulti = state.inspected.tracks.length > 1;
  if (!isMulti) {
    els.inspectorHeading.textContent = target.title;
    const artistText = target.artists?.length ? target.artists.join(", ") : "Unknown Artist";
    const yearText = target.year ? ` · ${target.year}` : "";
    const durText = target.duration_sec ? ` · ${formatDuration(target.duration_sec)}` : "";
    els.inspectorArtist.textContent = `${artistText}${yearText}${durText}`;
  } else {
    renderTracklistRows();
  }
  populateTagEditorForTrack(target);
  showToast(`Updated tags for "${target.title}"`);
});

els.applyBatchTagsBtn.addEventListener("click", () => {
  if (!state.inspected?.tracks?.length) return;
  const album = els.tagAlbum.value.trim();
  const yrRaw = parseInt(els.tagYear.value, 10);
  const year = Number.isFinite(yrRaw) ? yrRaw : null;
  const genre = els.tagGenre.value.trim();
  const coverUrl = els.tagCoverUrl.value.trim();

  let count = 0;
  state.inspected.tracks.forEach((t) => {
    if (!state.selectedIds.has(t.id)) return;
    if (album) t.album = album;
    if (year !== null) t.year = year;
    if (genre) t.genre = genre;
    if (coverUrl) t.cover_url = coverUrl;
    count += 1;
  });
  renderTracklistRows();
  populateTagEditorForTrack(getActiveTrack());
  showToast(`Applied shared tags to ${count} selected track(s)`);
});

els.enrichMbBtn.addEventListener("click", async () => {
  const target = getActiveTrack();
  if (!target) return;
  if (state.isDemo) {
    target.album_artist = target.album_artist || "Harborline";
    target.label = target.label || "Midnight Wax Records";
    target.total_tracks = target.total_tracks || state.inspected.tracks.length;
    target.disc_number = target.disc_number || 1;
    target.total_discs = target.total_discs || 1;
    target.musicbrainz_recording_id = "demo-mbid-recording-0001";
    populateTagEditorForTrack(target);
    showToast("Demo MusicBrainz / Picard metadata applied");
    return;
  }
  const origText = els.enrichMbBtn.textContent;
  els.enrichMbBtn.disabled = true;
  els.enrichMbBtn.textContent = "Matching…";
  try {
    const res = await fetch("/api/metadata/enrich", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(target),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "MusicBrainz lookup failed.");
    if (!data.matched) {
      showToast("No MusicBrainz match found for this track.");
      return;
    }
    Object.assign(target, data.track);
    populateTagEditorForTrack(target);
    renderTracklistRows();
    showToast(`Matched via MusicBrainz (${data.match_method}, ${Math.round(data.score)}%)`);
  } catch (err) {
    showToast(err.message || "Unable to enrich metadata.");
  } finally {
    els.enrichMbBtn.disabled = false;
    els.enrichMbBtn.textContent = origText;
  }
});

els.selectAllTracks.addEventListener("change", () => {
  if (!state.inspected) return;
  const checked = els.selectAllTracks.checked;
  state.selectedIds = checked ? new Set(state.inspected.tracks.map((t) => t.id)) : new Set();
  els.tracklistItems.querySelectorAll('input[type="checkbox"]').forEach((cb) => { cb.checked = checked; });
  updateSelectionSummary();
});

if (els.createCollectionFolder && els.collectionFolderName) {
  els.createCollectionFolder.addEventListener("change", () => {
    els.collectionFolderName.disabled = !els.createCollectionFolder.checked;
  });
}

els.downloadBtn.addEventListener("click", async () => {
  if (!state.inspected) return;
  const selectedTracks = state.inspected.tracks.filter((t) => state.selectedIds.has(t.id));
  if (!selectedTracks.length) return;
  if (state.isDemo) {
    runDemoDownload(selectedTracks);
    return;
  }
  const useCollectionFolder =
    els.collectionFolderRow &&
    !els.collectionFolderRow.hidden &&
    els.createCollectionFolder?.checked &&
    els.collectionFolderName?.value.trim();
  const collectionFolder = useCollectionFolder ? els.collectionFolderName.value.trim() : null;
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
        folder_structure: state.settings.folder_structure || "artist_album",
        collection_folder: collectionFolder,
        concurrent_downloads: Number(state.settings.concurrent_downloads || 3),
        skip_existing: state.settings.skip_existing !== false,
        normalize_audio: Boolean(state.settings.normalize_audio),
        enrich_musicbrainz: Boolean(state.settings.enrich_musicbrainz),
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

if (els.pauseAllBtn) {
  els.pauseAllBtn.addEventListener("click", async () => {
    const active = [...state.jobs.values()].filter((j) =>
      ["queued", "fetching", "converting", "tagging"].includes(j.status)
    );
    await Promise.all(active.map((j) => pauseJob(j)));
    updateQueueToolbar();
  });
}

if (els.resumeAllBtn) {
  els.resumeAllBtn.addEventListener("click", async () => {
    const paused = [...state.jobs.values()].filter((j) => j.status === "paused");
    await Promise.all(paused.map((j) => resumeJob(j)));
    updateQueueToolbar();
  });
}

els.clearQueueBtn.addEventListener("click", () => {
  for (const [id, job] of state.jobs.entries()) {
    if (["completed", "cancelled", "error"].includes(job.status)) {
      state.jobs.delete(id);
      document.getElementById(`job-${id}`)?.remove();
    }
  }
  updateQueueBadge();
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
      if (!els.viewHistory.hidden) renderHistory();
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
      state.settings = { ...state.settings, ...saved };
      applySettingsToControls(state.settings, health?.download_dir || "");
    }
  } catch {
    renderTemplateSample();
  }

  await fetchHistory();
  updateSourceChip();
  updateBatchCount();
  updateInspectorFormatBadge();
  updateQueueBadge();

  if (forceSetup || (health && !state.settings.setup_completed && !holdSplash)) {
    openSetupWizard();
  }
}

/* -------------------------------------------------------------------------- */
/* Manage Folders & Smart Playlists                                           */
/* -------------------------------------------------------------------------- */
const folderEls = {
  rootInput: document.getElementById("folders-root-input"),
  browseBtn: document.getElementById("folders-browse-btn"),
  setRootBtn: document.getElementById("folders-set-root-btn"),
  refreshBtn: document.getElementById("folders-refresh-btn"),
  openRootBtn: document.getElementById("folders-open-root-btn"),
  newFolderBtn: document.getElementById("new-folder-btn"),
  openOrganizeBtn: document.getElementById("open-organize-btn"),
  duplicatesBtn: document.getElementById("folders-duplicates-btn"),
  dupPanel: document.getElementById("duplicates-panel"),
  dupSummary: document.getElementById("duplicates-summary"),
  dupList: document.getElementById("duplicates-list"),
  dupDeleteBtn: document.getElementById("duplicates-delete-btn"),
  dupCloseBtn: document.getElementById("duplicates-close-btn"),
  foldersList: document.getElementById("folders-list"),
  activeTitle: document.getElementById("folders-active-title"),
  activeMeta: document.getElementById("folders-active-meta"),
  playAllBtn: document.getElementById("folders-play-all-btn"),
  exportM3uBtn: document.getElementById("folders-export-m3u-btn"),
  renameBtn: document.getElementById("folders-rename-btn"),
  deleteFolderBtn: document.getElementById("folders-delete-folder-btn"),
  syncActiveBtn: document.getElementById("folders-sync-active-btn"),
  search: document.getElementById("folders-search"),
  genreFilter: document.getElementById("folders-genre-filter"),
  artistFilter: document.getElementById("folders-artist-filter"),
  selectAll: document.getElementById("folders-select-all"),
  bulkBar: document.getElementById("folders-bulk-bar"),
  bulkCount: document.getElementById("folders-bulk-count"),
  targetSelect: document.getElementById("folders-target-select"),
  moveBtn: document.getElementById("folders-move-btn"),
  copyBtn: document.getElementById("folders-copy-btn"),
  convertBtn: document.getElementById("folders-convert-btn"),
  bulkDeleteBtn: document.getElementById("folders-bulk-delete-btn"),
  tracksList: document.getElementById("folders-tracks-list"),
  empty: document.getElementById("folders-empty"),

  fteDialog: document.getElementById("file-tag-editor-dialog"),
  fteCover: document.getElementById("fte-cover"),
  fteFilename: document.getElementById("fte-filename"),
  ftePathStatus: document.getElementById("fte-path-status"),
  fteSpecs: document.getElementById("fte-specs"),
  fteTitle: document.getElementById("fte-input-title"),
  fteArtists: document.getElementById("fte-input-artists"),
  fteAlbum: document.getElementById("fte-input-album"),
  fteAlbumArtist: document.getElementById("fte-input-album-artist"),
  fteYear: document.getElementById("fte-input-year"),
  fteTrack: document.getElementById("fte-input-track"),
  fteGenre: document.getElementById("fte-input-genre"),
  fteLabel: document.getElementById("fte-input-label"),
  fteIsrc: document.getElementById("fte-input-isrc"),
  fteCoverUrl: document.getElementById("fte-input-cover-url"),
  fteEnrichBtn: document.getElementById("fte-enrich-btn"),

  convDialog: document.getElementById("convert-dialog"),
  convCountNote: document.getElementById("convert-count-note"),
  convFormat: document.getElementById("conv-format"),
  convBitrate: document.getElementById("conv-bitrate"),
  convOutputFolder: document.getElementById("conv-output-folder"),
  convNormalize: document.getElementById("conv-normalize"),

  renameDialog: document.getElementById("rename-folder-dialog"),
  renameCurrent: document.getElementById("rename-folder-current"),
  renameInput: document.getElementById("rename-folder-input"),

  cfDialog: document.getElementById("create-folder-dialog"),
  cfForm: document.getElementById("create-folder-form"),
  cfName: document.getElementById("cf-name"),
  cfParent: document.getElementById("cf-parent"),
  cfTabRules: document.getElementById("cf-tab-rules"),
  cfTabManual: document.getElementById("cf-tab-manual"),
  cfRulesPane: document.getElementById("cf-rules-pane"),
  cfManualPane: document.getElementById("cf-manual-pane"),
  cfGenres: document.getElementById("cf-genres"),
  cfArtists: document.getElementById("cf-artists"),
  cfAlbums: document.getElementById("cf-albums"),
  cfYear: document.getElementById("cf-year"),
  cfFormat: document.getElementById("cf-format"),
  cfGenreChips: document.getElementById("cf-genre-chips"),
  cfArtistChips: document.getElementById("cf-artist-chips"),
  cfApplyExisting: document.getElementById("cf-apply-existing"),
  cfAutoApply: document.getElementById("cf-auto-apply"),
  cfMatchPreview: document.getElementById("cf-match-preview"),
  cfManualSummary: document.getElementById("cf-manual-summary"),
  cfSongSearch: document.getElementById("cf-song-search"),
  cfSelectedCount: document.getElementById("cf-selected-count"),
  cfClearSongsBtn: document.getElementById("cf-clear-songs-btn"),
  cfSongList: document.getElementById("cf-song-list"),

  orgDialog: document.getElementById("organize-dialog"),
  orgMode: document.getElementById("org-mode"),
  orgOnlyRoot: document.getElementById("org-only-root"),
};

function splitCsvTerms(raw) {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function formatRuleBadge(rule) {
  const mode = rule.action === "copy" ? "Auto-Copy" : "Auto-Move";
  const parts = [];
  if (rule.genres?.length) parts.push(rule.genres.join(", "));
  if (rule.artists?.length) parts.push(rule.artists.join(", "));
  if (rule.albums?.length) parts.push(rule.albums.join(", "));
  if (rule.year) parts.push(String(rule.year));
  if (rule.formats?.length) parts.push(rule.formats.map((f) => f.toUpperCase()).join("/"));
  return parts.length ? `${mode} · ${parts.join(" · ")}` : mode;
}

function trackMatchesDraftRule(track, draft) {
  const hasAny =
    draft.genres.length ||
    draft.artists.length ||
    draft.albums.length ||
    draft.year !== null ||
    draft.formats.length;
  if (!hasAny) return false;

  if (draft.genres.length) {
    const g = (track.genre || "").toLowerCase();
    if (!g || !draft.genres.some((term) => g.includes(term.toLowerCase()))) return false;
  }
  if (draft.artists.length) {
    const arts = (track.artists || []).map((a) => a.toLowerCase());
    if (!arts.length || !draft.artists.some((term) => arts.some((a) => a.includes(term.toLowerCase())))) return false;
  }
  if (draft.albums.length) {
    const alb = (track.album || "").toLowerCase();
    if (!alb || !draft.albums.some((term) => alb.includes(term.toLowerCase()))) return false;
  }
  if (draft.year !== null && track.year !== draft.year) return false;
  if (draft.formats.length && !draft.formats.includes((track.format || "").toLowerCase())) return false;
  return true;
}

function updateFoldersBadge() {
  const count = state.folderLib?.folders?.length || 0;
  els.foldersCount.textContent = String(count);
  els.foldersCount.hidden = count === 0;
}

function populateSelectOptions(selectEl, values, placeholder) {
  const prev = selectEl.value;
  selectEl.innerHTML = "";
  const first = document.createElement("option");
  first.value = "";
  first.textContent = placeholder;
  selectEl.append(first);
  values.forEach((v) => {
    const opt = document.createElement("option");
    opt.value = typeof v === "string" ? v : v.value;
    opt.textContent = typeof v === "string" ? v : v.label;
    selectEl.append(opt);
  });
  if ([...selectEl.options].some((o) => o.value === prev)) selectEl.value = prev;
}

async function loadFoldersLibrary() {
  try {
    const res = await fetch("/api/folders");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.folderLib = await res.json();
    folderEls.rootInput.value = state.folderLib.base_dir || "";
    updateFoldersBadge();

    populateSelectOptions(folderEls.genreFilter, state.folderLib.available_genres || [], "All Genres");
    populateSelectOptions(folderEls.artistFilter, state.folderLib.available_artists || [], "All Artists");

    const folderOpts = (state.folderLib.folders || []).map((f) => ({
      value: f.relative_path,
      label: f.relative_path,
    }));
    populateSelectOptions(folderEls.targetSelect, folderOpts, "Library Root");
    populateSelectOptions(folderEls.cfParent, folderOpts, "Library Root");
    if (folderEls.convOutputFolder) {
      populateSelectOptions(folderEls.convOutputFolder, folderOpts, "Same folder as original");
    }

    const validRel = new Set((state.folderLib.tracks || []).map((t) => t.rel_path));
    state.selectedFolderTracks = new Set([...state.selectedFolderTracks].filter((p) => validRel.has(p)));

    if (
      state.activeFolderFilter !== "__all__" &&
      state.activeFolderFilter !== "" &&
      !(state.folderLib.folders || []).some((f) => f.relative_path === state.activeFolderFilter)
    ) {
      state.activeFolderFilter = "__all__";
    }

    renderFoldersSidebar();
    renderFolderTracks();
    const totalTracks = (state.folderLib.tracks || []).length;
    if (els.playerCount) {
      els.playerCount.textContent = String(totalTracks);
      els.playerCount.hidden = totalTracks === 0;
    }
    if (typeof renderMusicPlayerLibrary === "function") renderMusicPlayerLibrary();
    if (typeof populateStemsTrackSelect === "function") populateStemsTrackSelect();
  } catch (err) {
    showToast(`Could not load music folders: ${err.message || "server unavailable"}`);
  }
}

function renderFoldersSidebar() {
  if (!state.folderLib) return;
  folderEls.foldersList.innerHTML = "";
  const tracks = state.folderLib.tracks || [];
  const rootCount = tracks.filter((t) => !t.folder).length;

  const makeRow = ({ key, label, count, rule }) => {
    const li = document.createElement("li");
    li.className = `folder-row${state.activeFolderFilter === key ? " is-active" : ""}`;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "folder-row-btn";
    btn.addEventListener("click", () => {
      state.activeFolderFilter = key;
      state.selectedFolderTracks.clear();
      renderFoldersSidebar();
      renderFolderTracks();
    });

    const top = document.createElement("div");
    top.className = "folder-row-top";
    const nameEl = document.createElement("span");
    nameEl.className = "folder-row-name";
    nameEl.textContent = label;
    const countEl = document.createElement("span");
    countEl.className = "folder-row-count";
    countEl.textContent = String(count);
    top.append(nameEl, countEl);
    btn.append(top);

    if (rule) {
      const badge = document.createElement("span");
      badge.className = `folder-rule-badge${rule.action === "move" ? " is-move" : ""}`;
      badge.textContent = formatRuleBadge(rule);
      btn.append(badge);
    }

    li.append(btn);

    if (rule) {
      const tools = document.createElement("div");
      tools.className = "folder-row-tools";
      const syncBtn = document.createElement("button");
      syncBtn.type = "button";
      syncBtn.className = "folder-mini-btn";
      syncBtn.title = "Sync rule now";
      syncBtn.textContent = "↻";
      syncBtn.addEventListener("click", () => syncFolderRule(rule.id));

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "folder-mini-btn";
      delBtn.title = "Remove auto-rule (keeps audio files)";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", () => deleteFolderRule(rule.id));
      tools.append(syncBtn, delBtn);
      li.append(tools);
    }
    return li;
  };

  folderEls.foldersList.append(
    makeRow({ key: "__all__", label: "All Music", count: tracks.length, rule: null }),
    makeRow({ key: "", label: "Library Root", count: rootCount, rule: null })
  );

  (state.folderLib.folders || []).forEach((f) => {
    folderEls.foldersList.append(
      makeRow({ key: f.relative_path, label: f.relative_path, count: f.track_count, rule: f.rule })
    );
  });
}

function getFilteredFolderTracks() {
  if (!state.folderLib) return [];
  const q = folderEls.search.value.trim().toLowerCase();
  const genre = folderEls.genreFilter.value.trim().toLowerCase();
  const artist = folderEls.artistFilter.value.trim().toLowerCase();
  return (state.folderLib.tracks || []).filter((t) => {
    if (state.activeFolderFilter === "" && t.folder !== "") return false;
    if (state.activeFolderFilter !== "__all__" && state.activeFolderFilter !== "" && t.folder !== state.activeFolderFilter) {
      return false;
    }
    if (genre && !(t.genre || "").toLowerCase().includes(genre)) return false;
    if (artist && !(t.artists || []).some((a) => a.toLowerCase().includes(artist))) return false;
    if (q) {
      const hay = [t.title, t.album, t.genre, t.filename, t.folder, ...(t.artists || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function updateFoldersBulkBar(visibleTracks) {
  const count = state.selectedFolderTracks.size;
  folderEls.bulkBar.hidden = count === 0;
  folderEls.bulkCount.textContent = `${count} track${count === 1 ? "" : "s"} selected`;
  folderEls.selectAll.checked =
    visibleTracks.length > 0 && visibleTracks.every((t) => state.selectedFolderTracks.has(t.rel_path));
}

function folderTrackToPlayerEntry(track) {
  return {
    id: `folder-${track.rel_path}`,
    rel_path: track.rel_path,
    title: track.title || track.filename,
    artists: track.artists?.length ? track.artists : ["Unknown Artist"],
    album: track.album || "",
    genre: track.genre || "",
    duration_sec: track.duration_sec || null,
    format: track.format || "flac",
    audio_url: `/api/folders/audio?path=${encodeURIComponent(track.rel_path)}`,
    cover_url: `/api/folders/cover?path=${encodeURIComponent(track.rel_path)}`,
  };
}

function renderFolderTracks() {
  if (!state.folderLib) return;
  const activeFolderObj = (state.folderLib.folders || []).find(
    (f) => f.relative_path === state.activeFolderFilter
  );
  const isRealSubfolder = state.activeFolderFilter !== "__all__" && state.activeFolderFilter !== "";
  if (state.activeFolderFilter === "__all__") {
    folderEls.activeTitle.textContent = "All Music";
  } else if (state.activeFolderFilter === "") {
    folderEls.activeTitle.textContent = "Library Root";
  } else {
    folderEls.activeTitle.textContent = state.activeFolderFilter;
  }

  const tracks = getFilteredFolderTracks();
  folderEls.activeMeta.textContent = `${tracks.length} track${tracks.length === 1 ? "" : "s"}${
    activeFolderObj?.rule ? ` · ${formatRuleBadge(activeFolderObj.rule)}` : ""
  }`;
  folderEls.syncActiveBtn.hidden = !activeFolderObj?.rule;
  folderEls.syncActiveBtn.dataset.ruleId = activeFolderObj?.rule?.id || "";
  if (folderEls.renameBtn) folderEls.renameBtn.hidden = !isRealSubfolder;
  if (folderEls.deleteFolderBtn) {
    folderEls.deleteFolderBtn.hidden = !(isRealSubfolder && activeFolderObj && activeFolderObj.track_count === 0);
  }
  if (folderEls.playAllBtn) folderEls.playAllBtn.disabled = tracks.length === 0;
  if (folderEls.exportM3uBtn) folderEls.exportM3uBtn.disabled = tracks.length === 0;

  updateFoldersBulkBar(tracks);
  folderEls.tracksList.innerHTML = "";
  folderEls.empty.hidden = tracks.length > 0;

  const folderQueue = tracks.map(folderTrackToPlayerEntry);
  const frag = document.createDocumentFragment();

  tracks.forEach((track, idx) => {
    const li = document.createElement("li");
    const isSel = state.selectedFolderTracks.has(track.rel_path);
    li.className = `folder-track-row${isSel ? " is-selected" : ""}`;

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = isSel;
    cb.setAttribute("aria-label", `Select ${track.title || track.filename}`);
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedFolderTracks.add(track.rel_path);
      else state.selectedFolderTracks.delete(track.rel_path);
      li.classList.toggle("is-selected", cb.checked);
      updateFoldersBulkBar(tracks);
    });

    const info = document.createElement("div");
    info.className = "folder-track-info";
    const title = document.createElement("span");
    title.className = "folder-track-title";
    title.textContent = track.title || track.filename;
    const sub = document.createElement("div");
    sub.className = "folder-track-sub";
    const artistTxt = (track.artists || []).join(", ") || "Unknown Artist";
    sub.append(document.createTextNode(`${artistTxt}${track.album ? ` · ${track.album}` : ""}`));
    if (track.genre) {
      const gBadge = document.createElement("span");
      gBadge.className = "folder-track-badge";
      gBadge.textContent = track.genre;
      sub.append(gBadge);
    }
    const fBadge = document.createElement("span");
    fBadge.className = "folder-track-badge";
    fBadge.textContent = track.folder || "Root";
    sub.append(fBadge);
    const fmtBadge = document.createElement("span");
    fmtBadge.className = "folder-track-badge";
    fmtBadge.textContent = `${(track.format || "").toUpperCase()} · ${formatBytes(track.file_size_bytes)}`;
    sub.append(fmtBadge);
    info.append(title, sub);

    const actions = document.createElement("div");
    actions.className = "folder-track-actions";
    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-secondary btn-sm";
    playBtn.textContent = "Play";
    playBtn.addEventListener("click", () => {
      openMiniPlayer(folderQueue[idx], folderQueue);
    });

    const stemsBtn = document.createElement("button");
    stemsBtn.type = "button";
    stemsBtn.className = "btn btn-ghost btn-sm";
    stemsBtn.textContent = "Stems";
    stemsBtn.title = "Open this track in Stem Studio";
    stemsBtn.addEventListener("click", () => openStemStudioForTrack(track.rel_path));

    const tagsBtn = document.createElement("button");
    tagsBtn.type = "button";
    tagsBtn.className = "btn btn-ghost btn-sm";
    tagsBtn.textContent = "Tags";
    tagsBtn.title = "Edit embedded tags";
    tagsBtn.addEventListener("click", () => openFileTagEditor(track.rel_path));

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-ghost btn-sm";
    copyBtn.textContent = "Copy";
    copyBtn.title = "Select track to duplicate into a folder";
    copyBtn.addEventListener("click", () => {
      state.selectedFolderTracks = new Set([track.rel_path]);
      renderFolderTracks();
      folderEls.targetSelect.focus();
    });

    actions.append(playBtn, stemsBtn, tagsBtn, copyBtn);
    li.append(cb, info, actions);
    frag.append(li);
  });
  folderEls.tracksList.append(frag);
}

async function transferSelectedTracks(action) {
  const sourcePaths = [...state.selectedFolderTracks];
  if (!sourcePaths.length) return;
  const targetFolder = folderEls.targetSelect.value || "";
  try {
    const res = await fetch("/api/folders/transfer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_paths: sourcePaths, target_folder: targetFolder, action }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const result = await res.json();
    const verb = action === "copy" ? "Duplicated" : "Moved";
    showToast(`${verb} ${result.processed} track${result.processed === 1 ? "" : "s"} to ${targetFolder || "Library Root"}`);
    state.selectedFolderTracks.clear();
    await loadFoldersLibrary();
    await fetchHistory();
  } catch (err) {
    showToast(`Transfer failed: ${err.message}`);
  }
}

async function syncFolderRule(ruleId) {
  if (!ruleId) return;
  try {
    const res = await fetch(`/api/folders/rules/${encodeURIComponent(ruleId)}/sync`, { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    showToast(`Synced rule: ${data.processed} track${data.processed === 1 ? "" : "s"} ${data.action === "copy" ? "copied" : "moved"}`);
    await loadFoldersLibrary();
    await fetchHistory();
  } catch (err) {
    showToast(`Could not sync rule: ${err.message}`);
  }
}

async function deleteFolderRule(ruleId) {
  try {
    const res = await fetch(`/api/folders/rules/${encodeURIComponent(ruleId)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast("Auto-rule removed (audio files kept on disk)");
    await loadFoldersLibrary();
  } catch (err) {
    showToast(`Could not remove rule: ${err.message}`);
  }
}

async function setLibraryRootFolder() {
  const newDir = folderEls.rootInput.value.trim();
  if (!newDir) return;
  const payload = { ...state.settings, download_dir: newDir };
  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    state.settings = await res.json();
    applySettingsToControls(state.settings, newDir);
    state.activeFolderFilter = "__all__";
    state.selectedFolderTracks.clear();
    await loadFoldersLibrary();
    showToast(`Active music library set to ${newDir}`);
  } catch (err) {
    showToast(`Could not change library folder: ${err.message}`);
  }
}

// Create Folder Dialog
function setCfModeTab(mode) {
  const isRules = mode === "rules";
  folderEls.cfTabRules.setAttribute("aria-selected", String(isRules));
  folderEls.cfTabManual.setAttribute("aria-selected", String(!isRules));
  folderEls.cfRulesPane.hidden = !isRules;
  folderEls.cfManualPane.hidden = isRules;
}

function getDraftRule() {
  const yearNum = Number.parseInt(folderEls.cfYear.value, 10);
  return {
    genres: splitCsvTerms(folderEls.cfGenres.value),
    artists: splitCsvTerms(folderEls.cfArtists.value),
    albums: splitCsvTerms(folderEls.cfAlbums.value),
    year: Number.isFinite(yearNum) ? yearNum : null,
    formats: folderEls.cfFormat.value ? [folderEls.cfFormat.value] : [],
  };
}

function renderCfChips(container, inputEl, values) {
  container.innerHTML = "";
  const active = new Set(splitCsvTerms(inputEl.value).map((s) => s.toLowerCase()));
  values.slice(0, 14).forEach((val) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `cf-chip${active.has(val.toLowerCase()) ? " is-active" : ""}`;
    btn.textContent = val;
    btn.addEventListener("click", () => {
      const cur = splitCsvTerms(inputEl.value);
      const existsIdx = cur.findIndex((c) => c.toLowerCase() === val.toLowerCase());
      if (existsIdx >= 0) cur.splice(existsIdx, 1);
      else cur.push(val);
      inputEl.value = cur.join(", ");
      renderCfChips(container, inputEl, values);
      updateCfMatchPreview();
    });
    container.append(btn);
  });
}

function updateCfMatchPreview() {
  const tracks = state.folderLib?.tracks || [];
  const draft = getDraftRule();
  const matched = tracks.filter((t) => trackMatchesDraftRule(t, draft)).length;
  folderEls.cfMatchPreview.textContent = `Matches ${matched} track${matched === 1 ? "" : "s"} in library`;
  const manualCount = state.cfSelectedTracks.size;
  folderEls.cfManualSummary.textContent = `${manualCount} song${manualCount === 1 ? "" : "s"} picked manually`;
  folderEls.cfSelectedCount.textContent = `${manualCount} song${manualCount === 1 ? "" : "s"} selected`;
}

function renderCfSongPicker() {
  const q = folderEls.cfSongSearch.value.trim().toLowerCase();
  const tracks = (state.folderLib?.tracks || []).filter((t) => {
    if (!q) return true;
    const hay = [t.title, t.album, t.genre, t.folder, ...(t.artists || [])].join(" ").toLowerCase();
    return hay.includes(q);
  });
  folderEls.cfSongList.innerHTML = "";
  if (!tracks.length) {
    const empty = document.createElement("li");
    empty.className = "mono-meta";
    empty.style.padding = "0.75rem";
    empty.textContent = "No matching tracks in your library.";
    folderEls.cfSongList.append(empty);
    return;
  }
  tracks.forEach((track) => {
    const li = document.createElement("li");
    const lbl = document.createElement("label");
    lbl.className = "cf-song-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = state.cfSelectedTracks.has(track.rel_path);
    cb.addEventListener("change", () => {
      if (cb.checked) state.cfSelectedTracks.add(track.rel_path);
      else state.cfSelectedTracks.delete(track.rel_path);
      updateCfMatchPreview();
    });
    const meta = document.createElement("div");
    meta.className = "cf-song-meta";
    const tEl = document.createElement("span");
    tEl.className = "cf-song-title";
    tEl.textContent = track.title || track.filename;
    const sEl = document.createElement("span");
    sEl.className = "cf-song-sub";
    sEl.textContent = `${(track.artists || []).join(", ") || "Unknown Artist"}${
      track.album ? ` · ${track.album}` : ""
    }${track.genre ? ` · ${track.genre}` : ""}`;
    meta.append(tEl, sEl);
    lbl.append(cb, meta);
    li.append(lbl);
    folderEls.cfSongList.append(li);
  });
}

function openCreateFolderDialog() {
  folderEls.cfName.value = "";
  folderEls.cfParent.value = "";
  folderEls.cfGenres.value = "";
  folderEls.cfArtists.value = "";
  folderEls.cfAlbums.value = "";
  folderEls.cfYear.value = "";
  folderEls.cfFormat.value = "";
  folderEls.cfSongSearch.value = "";
  folderEls.cfApplyExisting.checked = true;
  folderEls.cfAutoApply.checked = true;
  state.cfSelectedTracks = new Set(state.selectedFolderTracks);
  const copyRadio = folderEls.cfForm.querySelector('input[name="cf_action"][value="copy"]');
  if (copyRadio) copyRadio.checked = true;
  setCfModeTab("rules");
  renderCfChips(folderEls.cfGenreChips, folderEls.cfGenres, state.folderLib?.available_genres || []);
  renderCfChips(folderEls.cfArtistChips, folderEls.cfArtists, state.folderLib?.available_artists || []);
  renderCfSongPicker();
  updateCfMatchPreview();
  if (!folderEls.cfDialog.open) folderEls.cfDialog.showModal();
}

folderEls.cfTabRules.addEventListener("click", () => setCfModeTab("rules"));
folderEls.cfTabManual.addEventListener("click", () => setCfModeTab("manual"));
[folderEls.cfGenres, folderEls.cfArtists, folderEls.cfAlbums, folderEls.cfYear, folderEls.cfFormat].forEach((el) => {
  el.addEventListener("input", () => {
    renderCfChips(folderEls.cfGenreChips, folderEls.cfGenres, state.folderLib?.available_genres || []);
    renderCfChips(folderEls.cfArtistChips, folderEls.cfArtists, state.folderLib?.available_artists || []);
    updateCfMatchPreview();
  });
});
folderEls.cfSongSearch.addEventListener("input", renderCfSongPicker);
folderEls.cfClearSongsBtn.addEventListener("click", () => {
  state.cfSelectedTracks.clear();
  renderCfSongPicker();
  updateCfMatchPreview();
});

folderEls.cfDialog.addEventListener("close", async () => {
  const rv = folderEls.cfDialog.returnValue;
  folderEls.cfDialog.returnValue = "";
  if (rv !== "create") return;
  const name = folderEls.cfName.value.trim();
  if (!name) return;
  const action = folderEls.cfForm.querySelector('input[name="cf_action"]:checked')?.value || "copy";
  const draft = getDraftRule();
  const payload = {
    name,
    parent_folder: folderEls.cfParent.value || "",
    action,
    auto_apply: folderEls.cfAutoApply.checked,
    apply_to_existing: folderEls.cfApplyExisting.checked,
    genres: draft.genres,
    artists: draft.artists,
    albums: draft.albums,
    year: draft.year,
    formats: draft.formats,
    selected_tracks: [...state.cfSelectedTracks],
  };
  try {
    const res = await fetch("/api/folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const result = await res.json();
    state.activeFolderFilter = result.folder;
    state.selectedFolderTracks.clear();
    await loadFoldersLibrary();
    await fetchHistory();
    showToast(
      `Created "${result.folder}" (${result.processed} track${result.processed === 1 ? "" : "s"} ${
        action === "copy" ? "duplicated" : "moved"
      })`
    );
  } catch (err) {
    showToast(`Could not create folder: ${err.message}`);
  }
});

// Organize Dialog
folderEls.orgDialog.addEventListener("close", async () => {
  const rv = folderEls.orgDialog.returnValue;
  folderEls.orgDialog.returnValue = "";
  if (rv !== "organize") return;
  const action = folderEls.orgDialog.querySelector('input[name="org_action"]:checked')?.value || "move";
  try {
    const res = await fetch("/api/folders/organize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: folderEls.orgMode.value,
        action,
        only_root: folderEls.orgOnlyRoot.checked,
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await res.json();
    showToast(`Organized ${result.processed} track${result.processed === 1 ? "" : "s"} (${action})`);
    await loadFoldersLibrary();
    await fetchHistory();
  } catch (err) {
    showToast(`Could not organize library: ${err.message}`);
  }
});

folderEls.newFolderBtn.addEventListener("click", openCreateFolderDialog);
folderEls.openOrganizeBtn.addEventListener("click", () => {
  if (!folderEls.orgDialog.open) folderEls.orgDialog.showModal();
});
folderEls.refreshBtn.addEventListener("click", loadFoldersLibrary);
folderEls.setRootBtn.addEventListener("click", setLibraryRootFolder);
folderEls.browseBtn.addEventListener("click", async () => {
  const bridge = desktopBridge();
  if (bridge?.choose_download_folder) {
    const picked = await bridge.choose_download_folder();
    if (picked) {
      folderEls.rootInput.value = picked;
      await setLibraryRootFolder();
    }
  } else {
    showToast("Paste any folder path above and click Use Folder (native picker runs in the desktop app).");
    folderEls.rootInput.focus();
  }
});
folderEls.openRootBtn.addEventListener("click", () => {
  const target = folderEls.rootInput.value.trim() || state.settings.download_dir;
  const bridge = desktopBridge();
  if (bridge?.open_folder && target) bridge.open_folder(target);
  else showToast(`Music library folder: ${target || "~/Music/NeedleDrop"}`);
});
folderEls.search.addEventListener("input", debounce(renderFolderTracks, 120));
folderEls.genreFilter.addEventListener("change", renderFolderTracks);
folderEls.artistFilter.addEventListener("change", renderFolderTracks);
folderEls.selectAll.addEventListener("change", () => {
  const visible = getFilteredFolderTracks();
  if (folderEls.selectAll.checked) visible.forEach((t) => state.selectedFolderTracks.add(t.rel_path));
  else visible.forEach((t) => state.selectedFolderTracks.delete(t.rel_path));
  renderFolderTracks();
});
folderEls.moveBtn.addEventListener("click", () => transferSelectedTracks("move"));
folderEls.copyBtn.addEventListener("click", () => transferSelectedTracks("copy"));
folderEls.syncActiveBtn.addEventListener("click", () => syncFolderRule(folderEls.syncActiveBtn.dataset.ruleId));

function updateDupDeleteButton() {
  if (!folderEls.dupDeleteBtn) return;
  const count = state.selectedDupPaths.size;
  folderEls.dupDeleteBtn.disabled = count === 0;
  folderEls.dupDeleteBtn.textContent = count > 0 ? `Remove Selected (${count})` : "Remove Selected";
}

async function scanForDuplicates() {
  if (!folderEls.dupPanel || !folderEls.dupList || !folderEls.dupSummary) return;
  folderEls.dupPanel.hidden = false;
  folderEls.dupSummary.textContent = "Scanning library for duplicate tracks…";
  folderEls.dupList.innerHTML = "";
  state.selectedDupPaths.clear();
  updateDupDeleteButton();

  try {
    const res = await fetch("/api/folders/duplicates");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!data.groups.length) {
      folderEls.dupSummary.textContent = "No duplicate tracks found in this library.";
      return;
    }
    const reclaim = data.reclaimable_bytes ? formatBytes(data.reclaimable_bytes) : "0 KB";
    folderEls.dupSummary.textContent = `${data.groups.length} group${data.groups.length === 1 ? "" : "s"} · ${data.total_duplicate_files} extra cop${data.total_duplicate_files === 1 ? "y" : "ies"} (${reclaim})`;

    data.groups.forEach((group) => {
      const card = document.createElement("div");
      card.className = "dup-group";

      const head = document.createElement("div");
      head.className = "dup-group-head";
      const title = document.createElement("span");
      title.textContent = `${group.artist} — ${group.title}`;
      const badge = document.createElement("span");
      badge.className = group.same_folder ? "badge-mono badge-accent" : "badge-mono";
      badge.textContent = group.same_folder ? "SAME FOLDER" : "PLAYLIST COPY";
      head.append(title, badge);
      card.append(head);

      group.items.forEach((item, idx) => {
        const row = document.createElement("label");
        row.className = "dup-item-row";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.value = item.rel_path;
        // Pre-select extra copies only when they live in the exact same folder
        if (group.same_folder && idx > 0) {
          cb.checked = true;
          state.selectedDupPaths.add(item.rel_path);
        }
        cb.addEventListener("change", () => {
          if (cb.checked) state.selectedDupPaths.add(item.rel_path);
          else state.selectedDupPaths.delete(item.rel_path);
          updateDupDeleteButton();
        });
        const pathEl = document.createElement("span");
        pathEl.className = "dup-item-path";
        pathEl.textContent = item.rel_path;
        pathEl.title = item.rel_path;
        const meta = document.createElement("span");
        meta.className = "mono-meta";
        const sz = item.file_size_bytes ? formatBytes(item.file_size_bytes) : "";
        meta.textContent = `${(item.format || "").toUpperCase()} ${sz}`.trim();
        row.append(cb, pathEl, meta);
        card.append(row);
      });

      folderEls.dupList.append(card);
    });
    updateDupDeleteButton();
  } catch (err) {
    folderEls.dupSummary.textContent = `Could not scan duplicates: ${err.message}`;
  }
}

if (folderEls.duplicatesBtn) {
  folderEls.duplicatesBtn.addEventListener("click", scanForDuplicates);
}
if (folderEls.dupCloseBtn) {
  folderEls.dupCloseBtn.addEventListener("click", () => {
    folderEls.dupPanel.hidden = true;
    state.selectedDupPaths.clear();
    updateDupDeleteButton();
  });
}
if (folderEls.dupDeleteBtn) {
  folderEls.dupDeleteBtn.addEventListener("click", async () => {
    const paths = [...state.selectedDupPaths];
    if (!paths.length) return;
    if (!window.confirm(`Permanently delete ${paths.length} selected duplicate file${paths.length === 1 ? "" : "s"} from disk?`)) {
      return;
    }
    try {
      const res = await fetch("/api/folders/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_paths: paths }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      showToast(`Removed ${data.processed} duplicate file${data.processed === 1 ? "" : "s"}`);
      await loadFoldersLibrary();
      await scanForDuplicates();
    } catch (err) {
      showToast(`Could not remove files: ${err.message}`);
    }
  });
}

// ---------------------------------------------------------------------------
// v0.4.0 — In-Place Tag Editor, Format Converter, Rename/Delete/M3U8 & Toolbar
// ---------------------------------------------------------------------------
async function openFileTagEditor(relPath) {
  if (!folderEls.fteDialog || !relPath) return;
  state.editingRelPath = relPath;
  state.editingTags = null;
  folderEls.fteFilename.textContent = relPath.split("/").pop() || relPath;
  folderEls.ftePathStatus.textContent = "Reading embedded Mutagen tags…";
  folderEls.fteSpecs.innerHTML = "";
  folderEls.fteCover.onerror = () => {
    folderEls.fteCover.onerror = null;
    folderEls.fteCover.src = "/assets/demo-cover.jpg";
  };
  folderEls.fteCover.src = `/api/folders/cover?path=${encodeURIComponent(relPath)}&t=${Date.now()}`;
  folderEls.fteCoverUrl.value = "";
  folderEls.fteDialog.returnValue = "";
  if (!folderEls.fteDialog.open) folderEls.fteDialog.showModal();

  try {
    const res = await fetch(`/api/folders/tags?path=${encodeURIComponent(relPath)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    state.editingTags = data;
    folderEls.ftePathStatus.textContent = relPath;
    folderEls.fteTitle.value = data.title || "";
    folderEls.fteArtists.value = (data.artists || []).join(", ");
    folderEls.fteAlbum.value = data.album || "";
    folderEls.fteAlbumArtist.value = data.album_artist || "";
    folderEls.fteYear.value = data.year ? String(data.year) : "";
    folderEls.fteTrack.value = data.track_number ? String(data.track_number) : "";
    folderEls.fteGenre.value = data.genre || "";
    folderEls.fteLabel.value = data.label || "";
    folderEls.fteIsrc.value = data.isrc || "";

    const specs = [];
    if (data.format) specs.push(data.format.toUpperCase());
    if (data.sample_rate) specs.push(`${(data.sample_rate / 1000).toFixed(1).replace(/\.0$/, "")} kHz`);
    if (data.bits_per_sample) specs.push(`${data.bits_per_sample}-bit`);
    if (data.bitrate_kbps) specs.push(`${data.bitrate_kbps} kbps`);
    if (data.duration_sec) specs.push(formatDuration(data.duration_sec));
    if (data.file_size_bytes) specs.push(formatBytes(data.file_size_bytes));
    specs.forEach((s) => {
      const chip = document.createElement("span");
      chip.className = "badge-mono";
      chip.textContent = s;
      folderEls.fteSpecs.append(chip);
    });
  } catch (err) {
    folderEls.ftePathStatus.textContent = `Could not read tags: ${err.message}`;
  }
}

if (els.tagsEditBtn) {
  els.tagsEditBtn.addEventListener("click", () => {
    const relPath = els.tagsEditBtn.dataset.relPath || "";
    if (!relPath) return;
    if (els.tagsDialog.open) els.tagsDialog.close();
    openFileTagEditor(relPath);
  });
}

if (folderEls.fteEnrichBtn) {
  folderEls.fteEnrichBtn.addEventListener("click", async () => {
    const title = folderEls.fteTitle.value.trim();
    if (!title) {
      showToast("Enter a track title before enriching.");
      return;
    }
    const orig = folderEls.fteEnrichBtn.textContent;
    folderEls.fteEnrichBtn.disabled = true;
    folderEls.fteEnrichBtn.textContent = "Matching…";
    try {
      const yr = parseInt(folderEls.fteYear.value, 10);
      const trk = parseInt(folderEls.fteTrack.value, 10);
      const payload = {
        id: state.editingRelPath || "file",
        title,
        artists: splitCsvTerms(folderEls.fteArtists.value),
        album: folderEls.fteAlbum.value.trim(),
        album_artist: folderEls.fteAlbumArtist.value.trim(),
        year: Number.isFinite(yr) ? yr : null,
        track_number: Number.isFinite(trk) ? trk : null,
        genre: folderEls.fteGenre.value.trim(),
        label: folderEls.fteLabel.value.trim(),
        isrc: folderEls.fteIsrc.value.trim() || null,
      };
      const res = await fetch("/api/metadata/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (!data.matched) {
        showToast("No MusicBrainz match found for this track.");
        return;
      }
      const t = data.track || {};
      if (t.title) folderEls.fteTitle.value = t.title;
      if (t.artists?.length) folderEls.fteArtists.value = t.artists.join(", ");
      if (t.album) folderEls.fteAlbum.value = t.album;
      if (t.album_artist) folderEls.fteAlbumArtist.value = t.album_artist;
      if (t.year) folderEls.fteYear.value = String(t.year);
      if (t.track_number) folderEls.fteTrack.value = String(t.track_number);
      if (t.genre) folderEls.fteGenre.value = t.genre;
      if (t.label) folderEls.fteLabel.value = t.label;
      if (t.isrc) folderEls.fteIsrc.value = t.isrc;
      state.editingTags = { ...(state.editingTags || {}), ...t };
      showToast(`Matched via MusicBrainz (${Math.round(data.score || 0)}%)`);
    } catch (err) {
      showToast(`Enrichment failed: ${err.message}`);
    } finally {
      folderEls.fteEnrichBtn.disabled = false;
      folderEls.fteEnrichBtn.textContent = orig;
    }
  });
}

if (folderEls.fteDialog) {
  folderEls.fteDialog.addEventListener("close", async () => {
    const val = folderEls.fteDialog.returnValue;
    folderEls.fteDialog.returnValue = "";
    if (val !== "save" || !state.editingRelPath) return;
    const yr = parseInt(folderEls.fteYear.value, 10);
    const trk = parseInt(folderEls.fteTrack.value, 10);
    const payload = {
      rel_path: state.editingRelPath,
      title: folderEls.fteTitle.value.trim(),
      artists: splitCsvTerms(folderEls.fteArtists.value),
      album: folderEls.fteAlbum.value.trim(),
      album_artist: folderEls.fteAlbumArtist.value.trim(),
      year: Number.isFinite(yr) ? yr : null,
      track_number: Number.isFinite(trk) ? trk : null,
      total_tracks: state.editingTags?.total_tracks || null,
      genre: folderEls.fteGenre.value.trim(),
      label: folderEls.fteLabel.value.trim(),
      isrc: folderEls.fteIsrc.value.trim() || null,
      cover_url: folderEls.fteCoverUrl.value.trim() || null,
      musicbrainz_recording_id: state.editingTags?.musicbrainz_recording_id || null,
      musicbrainz_album_id: state.editingTags?.musicbrainz_album_id || null,
      musicbrainz_artist_id: state.editingTags?.musicbrainz_artist_id || null,
      musicbrainz_release_group_id: state.editingTags?.musicbrainz_release_group_id || null,
    };
    try {
      const res = await fetch("/api/folders/tags", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      showToast("Saved embedded tags to file");
      await loadFoldersLibrary();
      await fetchHistory();
    } catch (err) {
      showToast(`Could not save tags: ${err.message}`);
    }
  });
}

if (folderEls.playAllBtn) {
  folderEls.playAllBtn.addEventListener("click", () => {
    const visible = getFilteredFolderTracks();
    if (!visible.length) return;
    const queue = visible.map(folderTrackToPlayerEntry);
    openMiniPlayer(queue[0], queue);
    showToast(`Playing ${queue.length} track${queue.length === 1 ? "" : "s"}`);
  });
}

if (folderEls.exportM3uBtn) {
  folderEls.exportM3uBtn.addEventListener("click", () => {
    const url = `/api/folders/playlist.m3u8?folder=${encodeURIComponent(state.activeFolderFilter)}`;
    const a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.append(a);
    a.click();
    a.remove();
    showToast("Exporting .m3u8 playlist…");
  });
}

if (folderEls.renameBtn && folderEls.renameDialog) {
  folderEls.renameBtn.addEventListener("click", () => {
    const cur = state.activeFolderFilter;
    if (cur === "__all__" || cur === "") return;
    folderEls.renameCurrent.textContent = `Current folder: ${cur}`;
    folderEls.renameInput.value = cur.split("/").pop() || cur;
    folderEls.renameDialog.returnValue = "";
    folderEls.renameDialog.showModal();
  });

  folderEls.renameDialog.addEventListener("close", async () => {
    const val = folderEls.renameDialog.returnValue;
    folderEls.renameDialog.returnValue = "";
    if (val !== "rename") return;
    const oldFolder = state.activeFolderFilter;
    const newName = folderEls.renameInput.value.trim();
    if (!oldFolder || oldFolder === "__all__" || !newName) return;
    try {
      const res = await fetch("/api/folders/rename", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder: oldFolder, new_name: newName }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.activeFolderFilter = data.folder;
      showToast(`Renamed folder to ${data.folder}`);
      await loadFoldersLibrary();
      await fetchHistory();
    } catch (err) {
      showToast(`Could not rename folder: ${err.message}`);
    }
  });
}

if (folderEls.deleteFolderBtn) {
  folderEls.deleteFolderBtn.addEventListener("click", async () => {
    const cur = state.activeFolderFilter;
    if (cur === "__all__" || cur === "") return;
    try {
      const res = await fetch("/api/folders/delete-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder: cur }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      state.activeFolderFilter = "__all__";
      showToast(`Deleted empty folder ${cur}`);
      await loadFoldersLibrary();
    } catch (err) {
      showToast(`Could not delete folder: ${err.message}`);
    }
  });
}

if (folderEls.convertBtn && folderEls.convDialog) {
  folderEls.convertBtn.addEventListener("click", () => {
    const count = state.selectedFolderTracks.size;
    if (!count) return;
    folderEls.convCountNote.textContent = `Converting ${count} selected track${count === 1 ? "" : "s"} with bundled FFmpeg while preserving tags, cover art, and lyrics.`;
    folderEls.convDialog.returnValue = "";
    folderEls.convDialog.showModal();
  });

  folderEls.convDialog.addEventListener("close", async () => {
    const val = folderEls.convDialog.returnValue;
    folderEls.convDialog.returnValue = "";
    if (val !== "convert") return;
    const sourcePaths = [...state.selectedFolderTracks];
    if (!sourcePaths.length) return;
    const keepChoice = document.querySelector('input[name="conv_keep"]:checked')?.value || "keep";
    const targetFormat = folderEls.convFormat.value || "mp3";
    showToast(`Converting ${sourcePaths.length} track${sourcePaths.length === 1 ? "" : "s"} to ${targetFormat.toUpperCase()}…`);
    try {
      const res = await fetch("/api/folders/convert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_paths: sourcePaths,
          target_format: targetFormat,
          bitrate: folderEls.convBitrate.value || "auto",
          normalize_audio: Boolean(folderEls.convNormalize.checked),
          keep_originals: keepChoice !== "replace",
          output_folder: folderEls.convOutputFolder.value || "",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const parts = [`Converted ${data.converted}`];
      if (data.skipped) parts.push(`${data.skipped} skipped`);
      if (data.failed) parts.push(`${data.failed} failed`);
      showToast(parts.join(" · "));
      state.selectedFolderTracks.clear();
      await loadFoldersLibrary();
      await fetchHistory();
    } catch (err) {
      showToast(`Conversion failed: ${err.message}`);
    }
  });
}

if (folderEls.bulkDeleteBtn) {
  folderEls.bulkDeleteBtn.addEventListener("click", async () => {
    const paths = [...state.selectedFolderTracks];
    if (!paths.length) return;
    if (!window.confirm(`Permanently delete ${paths.length} selected file${paths.length === 1 ? "" : "s"} from disk?`)) {
      return;
    }
    try {
      const res = await fetch("/api/folders/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_paths: paths }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      showToast(`Deleted ${data.processed} file${data.processed === 1 ? "" : "s"}`);
      state.selectedFolderTracks.clear();
      await loadFoldersLibrary();
      await fetchHistory();
    } catch (err) {
      showToast(`Could not delete files: ${err.message}`);
    }
  });
}

// Roving-tabindex fallback for [role="toolbar"] when native focusgroup is unsupported
if (!("focusGroup" in HTMLElement.prototype)) {
  document.querySelectorAll('[role="toolbar"]').forEach((bar) => {
    const getItems = () =>
      [...bar.querySelectorAll("button")].filter((b) => !b.hidden && !b.disabled);
    const syncTabs = (activeEl = null) => {
      const items = getItems();
      if (!items.length) return;
      const target = activeEl && items.includes(activeEl) ? activeEl : items[0];
      items.forEach((b) => {
        b.tabIndex = b === target ? 0 : -1;
      });
    };
    syncTabs();
    bar.addEventListener("focusin", ({ target }) => {
      const items = getItems();
      if (items.includes(target)) syncTabs(target);
    });
    bar.addEventListener("keydown", (e) => {
      const items = getItems();
      if (!items.length) return;
      const idx = items.indexOf(document.activeElement);
      if (idx === -1) return;
      const rtl = getComputedStyle(bar).direction === "rtl";
      const nextStep = e.key === "ArrowRight" ? (rtl ? -1 : 1) : e.key === "ArrowLeft" ? (rtl ? 1 : -1) : 0;
      let nextIdx = -1;
      if (nextStep) nextIdx = (idx + nextStep + items.length) % items.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = items.length - 1;
      if (nextIdx >= 0) {
        e.preventDefault();
        syncTabs(items[nextIdx]);
        items[nextIdx].focus();
      }
    });
  });
}

// Reset stale returnValue on close for all dialogs
document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.addEventListener("close", () => {
    if (dialog.returnValue) {
      queueMicrotask(() => {
        dialog.returnValue = "";
      });
    }
  });
});

// Light-dismiss fallback for browsers without <dialog closedby="any">
if (!("closedBy" in HTMLDialogElement.prototype)) {
  const isOutside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  document.querySelectorAll('dialog[closedby="any"]').forEach((dialog) => {
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (e) => {
      pressedOutside = isOutside(e, dialog);
    });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutside(e, dialog)) dialog.close();
    });
  });
}

/* -------------------------------------------------------------------------- */
/* Music Player, 2000s Light-Show Visualizer, 5-Band EQ & Sleep Timer         */
/* -------------------------------------------------------------------------- */
const pvEls = {
  stage: document.getElementById("player-viz-stage"),
  canvas: document.getElementById("player-visualizer"),
  presetBtns: [...document.querySelectorAll("[data-viz-preset]")],
  autoCycleBtn: document.getElementById("pv-autocycle-btn"),
  fullscreenBtn: document.getElementById("pv-fullscreen-btn"),
  demoBtn: document.getElementById("pv-demo-btn"),
  refreshBtn: document.getElementById("pv-refresh-btn"),
  cover: document.getElementById("pv-cover"),
  title: document.getElementById("pv-title"),
  format: document.getElementById("pv-format"),
  artist: document.getElementById("pv-artist"),
  lyricOverlay: document.getElementById("pv-lyric-overlay"),
  splitBtn: document.getElementById("pv-split-btn"),
  time: document.getElementById("pv-time"),
  seek: document.getElementById("pv-seek"),
  duration: document.getElementById("pv-duration"),
  shuffleBtn: document.getElementById("pv-shuffle-btn"),
  prevBtn: document.getElementById("pv-prev-btn"),
  playBtn: document.getElementById("pv-play-btn"),
  nextBtn: document.getElementById("pv-next-btn"),
  repeatBtn: document.getElementById("pv-repeat-btn"),
  speedBtn: document.getElementById("pv-speed-btn"),
  queuePos: document.getElementById("pv-queue-pos"),
  muteBtn: document.getElementById("pv-mute-btn"),
  volume: document.getElementById("pv-volume"),
  analytics: document.getElementById("pv-analytics"),
  playAllBtn: document.getElementById("pv-play-all-btn"),
  search: document.getElementById("pv-search"),
  folderFilter: document.getElementById("pv-folder-filter"),
  empty: document.getElementById("pv-empty"),
  tracksList: document.getElementById("pv-tracks-list"),
  eqPresetBtns: [...document.querySelectorAll("[data-eq-preset]")],
  eqSliders: [...document.querySelectorAll("[data-eq-index]")],
  sleepBtns: [...document.querySelectorAll("[data-sleep-min]")],
  sleepCountdown: document.getElementById("pv-sleep-countdown"),
  lyricsBox: document.getElementById("pv-lyrics-box"),
};

const studioEngine = pvEls.canvas ? new StudioAudioEngine(els.mpAudio, pvEls.canvas) : null;
let vizContentSkipped = false;
let lastActiveLyricIdx = -2;

function updateVizPresetButtons(presetId) {
  pvEls.presetBtns.forEach((btn) => {
    const active = btn.dataset.vizPreset === presetId;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

if (studioEngine) {
  studioEngine.onPresetChange = (presetId) => updateVizPresetButtons(presetId);
}

function startPlayerVisualizerIfVisible() {
  if (!studioEngine) return;
  if (state.activeView !== "player" || document.hidden || vizContentSkipped) return;
  studioEngine.start();
}

function stopPlayerVisualizer() {
  studioEngine?.stop();
}

function cycleVisualizerPreset() {
  if (!studioEngine) return;
  const next = studioEngine.cyclePreset();
  showToast(`Visualizer: ${next.label}`);
}

function toggleVisualizerFullscreen() {
  if (!studioEngine || !pvEls.stage) return;
  studioEngine.toggleFullscreen(pvEls.stage);
}

if (pvEls.stage) {
  // Pause canvas loop automatically when browser skips rendering off-screen stage
  pvEls.stage.addEventListener("contentvisibilityautostatechange", (event) => {
    vizContentSkipped = Boolean(event.skipped);
    if (event.skipped) stopPlayerVisualizer();
    else startPlayerVisualizerIfVisible();
  });

  if (!("contentVisibility" in document.documentElement.style) && typeof IntersectionObserver !== "undefined") {
    const vizObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          vizContentSkipped = !entry.isIntersecting;
          if (entry.isIntersecting) startPlayerVisualizerIfVisible();
          else stopPlayerVisualizer();
        });
      },
      { rootMargin: "160px" }
    );
    vizObserver.observe(pvEls.stage);
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopPlayerVisualizer();
  else startPlayerVisualizerIfVisible();
});

function syncFullPlayerPlayState(playing) {
  if (pvEls.playBtn) pvEls.playBtn.textContent = playing ? "Pause" : "Play";
  if (pvEls.tracksList) {
    const activeId = state.currentPlayerEntryId;
    pvEls.tracksList.querySelectorAll(".pv-track-row").forEach((row) => {
      row.classList.toggle("is-playing", Boolean(activeId && row.dataset.entryId === activeId));
    });
  }
}

function syncFullPlayerTime(curSec, durSec) {
  if (!pvEls.seek || !pvEls.time || !pvEls.duration) return;
  const pct = durSec > 0 ? Math.min(100, (curSec / durSec) * 100) : 0;
  pvEls.seek.value = String(pct);
  syncSliderVisual(pvEls.seek);
  pvEls.time.textContent = formatDuration(curSec);
  pvEls.duration.textContent = formatDuration(durSec);
}

function syncFullPlayerVolume(val, muted) {
  if (pvEls.volume) {
    pvEls.volume.value = String(val);
    syncSliderVisual(pvEls.volume);
  }
  if (pvEls.muteBtn) {
    pvEls.muteBtn.setAttribute("aria-pressed", String(Boolean(muted)));
    pvEls.muteBtn.textContent = muted ? "Muted" : "Vol";
  }
}

function syncFullPlayerHUD() {
  if (!pvEls.title) return;
  const entry = getActivePlayerEntry();
  if (!entry) {
    pvEls.cover.src = "/assets/demo-cover.jpg";
    pvEls.title.textContent = "Select a track to play";
    pvEls.artist.textContent = "Your installed library appears below";
    pvEls.format.textContent = "READY";
    pvEls.splitBtn.disabled = true;
    pvEls.lyricOverlay.hidden = true;
    syncFullPlayerTime(0, 0);
    syncFullPlayerPlayState(false);
  } else {
    pvEls.cover.onerror = () => {
      pvEls.cover.onerror = null;
      pvEls.cover.src = "/assets/demo-cover.jpg";
    };
    pvEls.cover.src = entry.cover_url || "/assets/demo-cover.jpg";
    pvEls.title.textContent = entry.title;
    pvEls.artist.textContent = entry.artists?.join(", ") || "Unknown Artist";
    pvEls.format.textContent = (entry.format || "flac").toUpperCase();
    pvEls.splitBtn.disabled = !entry.rel_path;
    const playing = entry.demo ? state.demoPlaying : !els.mpAudio.paused;
    syncFullPlayerPlayState(playing);
    if (entry.demo) syncFullPlayerTime(state.demoElapsedSec, state.demoDurationSec);
    else syncFullPlayerTime(els.mpAudio.currentTime || 0, els.mpAudio.duration || 0);
  }

  const labels = { off: "Off", all: "All", one: "One" };
  if (pvEls.shuffleBtn) pvEls.shuffleBtn.setAttribute("aria-pressed", String(state.playerShuffle));
  if (pvEls.repeatBtn) {
    pvEls.repeatBtn.textContent = `Repeat: ${labels[state.playerRepeat]}`;
    pvEls.repeatBtn.setAttribute("aria-pressed", String(state.playerRepeat !== "off"));
  }
  if (pvEls.speedBtn) pvEls.speedBtn.textContent = `${state.playerSpeed}×`;
  if (pvEls.queuePos) {
    const total = state.playerQueue.length;
    const show = total > 0 && state.playerIndex >= 0;
    pvEls.queuePos.hidden = !show;
    if (show) pvEls.queuePos.textContent = `${state.playerIndex + 1} / ${total}`;
  }
  syncFullPlayerVolume(els.mpVolume.value, els.mpAudio.muted);
}

function renderFullPlayerLyricsList(message = "") {
  if (!pvEls.lyricsBox) return;
  lastActiveLyricIdx = -2;
  pvEls.lyricsBox.innerHTML = "";
  if (message) {
    const p = document.createElement("p");
    p.className = "panel-note";
    p.textContent = message;
    pvEls.lyricsBox.append(p);
    return;
  }
  if (!state.currentLyricsLines.length) {
    const p = document.createElement("p");
    p.className = "panel-note";
    p.textContent = "No timestamped lyrics found for this track.";
    pvEls.lyricsBox.append(p);
    if (pvEls.lyricOverlay) pvEls.lyricOverlay.hidden = true;
    return;
  }
  const frag = document.createDocumentFragment();
  state.currentLyricsLines.forEach((line, idx) => {
    const div = document.createElement("div");
    div.className = "pv-lyric-line";
    div.dataset.lyricIdx = String(idx);
    div.textContent = line.text;
    frag.append(div);
  });
  pvEls.lyricsBox.append(frag);
}

function updateFullPlayerLyrics(activeText, activeIdx) {
  if (pvEls.lyricOverlay) {
    if (activeIdx >= 0 && activeText) {
      pvEls.lyricOverlay.textContent = activeText;
      pvEls.lyricOverlay.hidden = false;
    } else {
      pvEls.lyricOverlay.hidden = true;
    }
  }
  if (!pvEls.lyricsBox || activeIdx === lastActiveLyricIdx) return;
  lastActiveLyricIdx = activeIdx;
  pvEls.lyricsBox.querySelectorAll(".pv-lyric-line").forEach((node) => {
    const isAct = Number(node.dataset.lyricIdx) === activeIdx;
    node.classList.toggle("is-active", isAct);
    if (isAct && state.activeView === "player") {
      node.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  });
}

function renderMusicPlayerLibrary() {
  if (!pvEls.tracksList) return;
  const lib = state.folderLib;
  const allTracks = lib?.tracks || [];

  if (pvEls.folderFilter) {
    const prev = pvEls.folderFilter.value || "__all__";
    pvEls.folderFilter.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "__all__";
    allOpt.textContent = "All Folders";
    pvEls.folderFilter.append(allOpt);
    (lib?.folders || []).forEach((f) => {
      const opt = document.createElement("option");
      opt.value = f.relative_path;
      opt.textContent = f.relative_path;
      pvEls.folderFilter.append(opt);
    });
    pvEls.folderFilter.value = [...pvEls.folderFilter.options].some((o) => o.value === prev)
      ? prev
      : "__all__";
  }

  const q = (pvEls.search?.value || "").trim().toLowerCase();
  const folder = pvEls.folderFilter?.value || "__all__";
  const filtered = allTracks.filter((t) => {
    if (folder !== "__all__" && t.folder !== folder) return false;
    if (q) {
      const hay = [t.title, t.album, t.genre, t.filename, ...(t.artists || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const totalSec = filtered.reduce((acc, t) => acc + (Number(t.duration_sec) || 0), 0);
  if (pvEls.analytics) {
    pvEls.analytics.textContent = `${filtered.length} track${filtered.length === 1 ? "" : "s"}${
      totalSec > 0 ? ` · ${formatDuration(totalSec)} total` : ""
    }`;
  }
  if (pvEls.playAllBtn) pvEls.playAllBtn.disabled = filtered.length === 0;
  if (pvEls.empty) pvEls.empty.hidden = filtered.length > 0;

  const queue = filtered.map(folderTrackToPlayerEntry);
  pvEls.tracksList.innerHTML = "";
  const frag = document.createDocumentFragment();
  filtered.forEach((track, idx) => {
    const entry = queue[idx];
    const li = document.createElement("li");
    li.className = `pv-track-row${state.currentPlayerEntryId === entry.id ? " is-playing" : ""}`;
    li.dataset.entryId = entry.id;

    const img = document.createElement("img");
    img.className = "pv-track-thumb";
    img.width = 38;
    img.height = 38;
    img.loading = "lazy";
    img.alt = "";
    img.onerror = () => {
      img.onerror = null;
      img.src = "/assets/demo-cover.jpg";
    };
    img.src = entry.cover_url;

    const info = document.createElement("div");
    info.className = "pv-track-info";
    const tEl = document.createElement("span");
    tEl.className = "pv-track-title";
    tEl.textContent = entry.title;
    const sEl = document.createElement("span");
    sEl.className = "pv-track-sub";
    const dur = track.duration_sec ? ` · ${formatDuration(track.duration_sec)}` : "";
    sEl.textContent = `${entry.artists.join(", ")}${track.album ? ` · ${track.album}` : ""} · ${(entry.format || "").toUpperCase()}${dur}`;
    info.append(tEl, sEl);

    const acts = document.createElement("div");
    acts.className = "pv-track-actions";
    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn btn-secondary btn-sm";
    playBtn.textContent = "Play";
    playBtn.addEventListener("click", () => {
      openMiniPlayer(entry, queue);
      startPlayerVisualizerIfVisible();
    });
    const stemsBtn = document.createElement("button");
    stemsBtn.type = "button";
    stemsBtn.className = "btn btn-ghost btn-sm";
    stemsBtn.textContent = "Stems";
    stemsBtn.title = "Open in Stem Studio";
    stemsBtn.addEventListener("click", () => openStemStudioForTrack(track.rel_path));
    acts.append(playBtn, stemsBtn);

    li.append(img, info, acts);
    frag.append(li);
  });
  pvEls.tracksList.append(frag);
}

// Visualizer & Transport Listeners
pvEls.presetBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    studioEngine?.setPreset(btn.dataset.vizPreset);
    startPlayerVisualizerIfVisible();
  });
});

pvEls.autoCycleBtn?.addEventListener("click", () => {
  const next = pvEls.autoCycleBtn.getAttribute("aria-pressed") !== "true";
  pvEls.autoCycleBtn.setAttribute("aria-pressed", String(next));
  studioEngine?.setAutoCycle(next);
  showToast(next ? "Visualizer Auto-Cycle enabled (14s)" : "Auto-Cycle off");
});

pvEls.fullscreenBtn?.addEventListener("click", toggleVisualizerFullscreen);
pvEls.refreshBtn?.addEventListener("click", loadFoldersLibrary);
pvEls.demoBtn?.addEventListener("click", () => {
  const demoTrack = {
    id: "demo-viz-01",
    title: DEMO_PAYLOAD.tracks[0].title,
    artists: DEMO_PAYLOAD.tracks[0].artists,
    format: "flac",
    cover_url: "/assets/demo-cover.jpg",
    demo: true,
  };
  openMiniPlayer(demoTrack, [demoTrack]);
  startPlayerVisualizerIfVisible();
});
pvEls.splitBtn?.addEventListener("click", () => {
  const entry = getActivePlayerEntry();
  if (entry?.rel_path) openStemStudioForTrack(entry.rel_path);
});
pvEls.playAllBtn?.addEventListener("click", () => {
  const firstBtn = pvEls.tracksList?.querySelector(".pv-track-actions .btn-secondary");
  if (firstBtn) firstBtn.click();
});
pvEls.shuffleBtn?.addEventListener("click", toggleMiniPlayerShuffle);
pvEls.prevBtn?.addEventListener("click", () => stepMiniPlayer(-1));
pvEls.playBtn?.addEventListener("click", () => {
  if (!getActivePlayerEntry()) {
    pvEls.demoBtn?.click();
    return;
  }
  toggleMiniPlayerPlay();
});
pvEls.nextBtn?.addEventListener("click", () => stepMiniPlayer(1));
pvEls.repeatBtn?.addEventListener("click", cycleMiniPlayerRepeat);
pvEls.speedBtn?.addEventListener("click", cycleMiniPlayerSpeed);
pvEls.muteBtn?.addEventListener("click", () => els.mpMuteBtn.click());
pvEls.seek?.addEventListener("input", () => {
  els.mpSeek.value = pvEls.seek.value;
  els.mpSeek.dispatchEvent(new Event("input"));
});
pvEls.volume?.addEventListener("input", () => {
  els.mpVolume.value = pvEls.volume.value;
  els.mpVolume.dispatchEvent(new Event("input"));
});
pvEls.search?.addEventListener("input", debounce(renderMusicPlayerLibrary, 120));
pvEls.folderFilter?.addEventListener("change", renderMusicPlayerLibrary);

// 5-Band Graphic Equalizer + Persistence
function applyEqBandUI(idx, val) {
  const slider = pvEls.eqSliders.find((s) => Number(s.dataset.eqIndex) === idx);
  const label = document.getElementById(`eq-val-${idx}`);
  const num = Number(val) || 0;
  if (slider) {
    slider.value = String(num);
    syncSliderVisual(slider);
  }
  if (label) label.textContent = `${num > 0 ? "+" : ""}${num.toFixed(1)} dB`;
  studioEngine?.setEqBand(idx, num);
}

function saveEqGains() {
  try {
    const gains = pvEls.eqSliders.map((s) => Number(s.value) || 0);
    localStorage.setItem("nd-eq-gains", JSON.stringify(gains));
  } catch {
    // Ignore storage errors
  }
}

function applyEqPreset(presetKey, announce = true) {
  const preset = EQ_PRESETS[presetKey];
  if (!preset) return;
  preset.gains.forEach((g, idx) => applyEqBandUI(idx, g));
  pvEls.eqPresetBtns.forEach((btn) => {
    btn.setAttribute("aria-pressed", String(btn.dataset.eqPreset === presetKey));
  });
  saveEqGains();
  if (announce) showToast(`EQ Preset: ${preset.label}`);
}

pvEls.eqSliders.forEach((slider) => {
  const idx = Number(slider.dataset.eqIndex);
  syncSliderVisual(slider);
  slider.addEventListener("input", () => {
    applyEqBandUI(idx, slider.value);
    pvEls.eqPresetBtns.forEach((b) => b.setAttribute("aria-pressed", "false"));
    saveEqGains();
  });
});
pvEls.eqPresetBtns.forEach((btn) => {
  btn.addEventListener("click", () => applyEqPreset(btn.dataset.eqPreset));
});

try {
  const savedEq = JSON.parse(localStorage.getItem("nd-eq-gains") || "null");
  if (Array.isArray(savedEq) && savedEq.length === EQ_BANDS.length) {
    savedEq.forEach((g, idx) => applyEqBandUI(idx, g));
    pvEls.eqPresetBtns.forEach((b) => b.setAttribute("aria-pressed", "false"));
  }
} catch {
  // Ignore invalid stored EQ
}

// Sleep Timer with smooth 5-second fade-out
function clearSleepTimer() {
  if (state.sleepTimerId) {
    clearInterval(state.sleepTimerId);
    state.sleepTimerId = null;
  }
  state.sleepMinutes = 0;
  state.sleepEndsAt = 0;
  if (state.sleepSavedVol !== null) {
    els.mpAudio.volume = state.sleepSavedVol;
    state.sleepSavedVol = null;
  }
  if (pvEls.sleepCountdown) pvEls.sleepCountdown.textContent = "Off";
  pvEls.sleepBtns.forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.sleepMin) === 0)));
}

function setSleepTimer(minutes) {
  clearSleepTimer();
  const min = Number(minutes) || 0;
  if (min <= 0) {
    showToast("Sleep timer off");
    return;
  }
  state.sleepMinutes = min;
  state.sleepEndsAt = Date.now() + min * 60 * 1000;
  state.sleepSavedVol = Number(els.mpVolume.value) / 100;
  pvEls.sleepBtns.forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.sleepMin) === min)));
  const tick = () => {
    const remMs = state.sleepEndsAt - Date.now();
    if (remMs <= 0) {
      stopDemoPlayback();
      els.mpAudio.pause();
      els.mpPlayBtn.textContent = "Play";
      clearSleepTimer();
      showToast("Sleep timer paused playback.");
      return;
    }
    const remSec = Math.ceil(remMs / 1000);
    if (pvEls.sleepCountdown) pvEls.sleepCountdown.textContent = formatDuration(remSec);
    if (remMs <= 5000 && state.sleepSavedVol !== null) {
      els.mpAudio.volume = Math.max(0, state.sleepSavedVol * (remMs / 5000));
    }
  };
  tick();
  state.sleepTimerId = setInterval(tick, 500);
  showToast(`Sleep timer set for ${min} min`);
}

pvEls.sleepBtns.forEach((btn) => {
  btn.addEventListener("click", () => setSleepTimer(btn.dataset.sleepMin));
});
syncSliderVisual(pvEls.seek);
syncSliderVisual(pvEls.volume);

/* -------------------------------------------------------------------------- */
/* Stem Studio DAW Mixer (inspired by danielravina/stemkit)                   */
/* -------------------------------------------------------------------------- */
const stemEls = {
  engineBadge: document.getElementById("stems-engine-badge"),
  installBtn: document.getElementById("stems-install-ai-btn"),
  engineNote: document.getElementById("stems-engine-note"),
  srcLibBtn: document.getElementById("stems-src-lib-btn"),
  srcUrlBtn: document.getElementById("stems-src-url-btn"),
  libField: document.getElementById("stems-lib-field"),
  urlField: document.getElementById("stems-url-field"),
  form: document.getElementById("stems-form"),
  trackSelect: document.getElementById("stems-track-select"),
  urlInput: document.getElementById("stems-url-input"),
  countSelect: document.getElementById("stems-count-select"),
  engineSelect: document.getElementById("stems-engine-select"),
  formatSelect: document.getElementById("stems-format-select"),
  separateBtn: document.getElementById("stems-separate-btn"),
  progressCard: document.getElementById("stems-progress-card"),
  progressLabel: document.getElementById("stems-progress-label"),
  progressPct: document.getElementById("stems-progress-pct"),
  progressFill: document.getElementById("stems-progress-fill"),
  mixerCard: document.getElementById("stems-mixer-card"),
  mixerTitle: document.getElementById("stems-mixer-title"),
  mixerMeta: document.getElementById("stems-mixer-meta"),
  presetBtns: [...document.querySelectorAll("[data-stem-preset]")],
  playBtn: document.getElementById("stems-play-btn"),
  stopBtn: document.getElementById("stems-stop-btn"),
  time: document.getElementById("stems-time"),
  seek: document.getElementById("stems-seek"),
  duration: document.getElementById("stems-duration"),
  lanes: document.getElementById("stems-lanes"),
  exportFormat: document.getElementById("stems-export-format"),
  exportBtn: document.getElementById("stems-export-btn"),
  exportResult: document.getElementById("stems-export-result"),
  refreshBtn: document.getElementById("stems-refresh-btn"),
  projectsEmpty: document.getElementById("stems-projects-empty"),
  projectsList: document.getElementById("stems-projects-list"),
};

const stemMixer = new StemMixerController({
  onStateChange: () => syncStemMixerUI(),
  onTimeUpdate: (cur, dur) => {
    if (!stemEls.seek || !stemEls.time || !stemEls.duration) return;
    stemEls.time.textContent = formatDuration(cur);
    stemEls.duration.textContent = formatDuration(dur);
    stemEls.seek.value = String(dur > 0 ? Math.min(100, (cur / dur) * 100) : 0);
    syncSliderVisual(stemEls.seek);
  },
});

function populateStemsTrackSelect() {
  if (!stemEls.trackSelect) return;
  const tracks = state.folderLib?.tracks || [];
  const prev = stemEls.trackSelect.value;
  stemEls.trackSelect.innerHTML = "";
  if (!tracks.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No library tracks found — paste a URL or download music";
    stemEls.trackSelect.append(opt);
    return;
  }
  const frag = document.createDocumentFragment();
  tracks.forEach((t) => {
    const opt = document.createElement("option");
    opt.value = t.rel_path;
    const artist = (t.artists || []).join(", ");
    opt.textContent = `${artist ? `${artist} — ` : ""}${t.title || t.filename} [${(t.format || "").toUpperCase()}]`;
    frag.append(opt);
  });
  stemEls.trackSelect.append(frag);
  if (prev && [...stemEls.trackSelect.options].some((o) => o.value === prev)) {
    stemEls.trackSelect.value = prev;
  }
}

function setStemsSourceMode(mode) {
  state.stemsSourceMode = mode;
  const isLib = mode === "library";
  stemEls.srcLibBtn?.classList.toggle("is-active", isLib);
  stemEls.srcUrlBtn?.classList.toggle("is-active", !isLib);
  stemEls.srcLibBtn?.setAttribute("aria-selected", String(isLib));
  stemEls.srcUrlBtn?.setAttribute("aria-selected", String(!isLib));
  if (stemEls.libField) stemEls.libField.hidden = !isLib;
  if (stemEls.urlField) stemEls.urlField.hidden = isLib;
}

stemEls.srcLibBtn?.addEventListener("click", () => setStemsSourceMode("library"));
stemEls.srcUrlBtn?.addEventListener("click", () => setStemsSourceMode("url"));

async function loadStemsEngine() {
  if (!stemEls.engineBadge) return;
  try {
    const res = await fetch("/api/stems/engine");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.stemsEngine = data;
    if (data.ai_engine_installed) {
      stemEls.engineBadge.textContent = `AI Demucs Ready (${data.accelerator.toUpperCase()})`;
      stemEls.engineBadge.classList.add("badge-accent");
      if (stemEls.installBtn) {
        stemEls.installBtn.textContent = "AI Engine Installed";
        stemEls.installBtn.disabled = true;
      }
    } else if (data.install_status === "installing") {
      stemEls.engineBadge.textContent = "Installing AI (~2 GB)…";
      stemEls.engineBadge.classList.remove("badge-accent");
      if (stemEls.installBtn) {
        stemEls.installBtn.textContent = "Installing…";
        stemEls.installBtn.disabled = true;
      }
      if (stemEls.engineNote && data.install_message) {
        stemEls.engineNote.textContent = data.install_message;
      }
      if (!state.stemsInstallTimer) {
        state.stemsInstallTimer = setInterval(loadStemsEngine, 2000);
      }
    } else {
      stemEls.engineBadge.textContent = data.fast_dsp_available
        ? "Fast DSP Ready (FFmpeg)"
        : "FFmpeg Missing";
      stemEls.engineBadge.classList.remove("badge-accent");
      if (stemEls.installBtn) {
        stemEls.installBtn.textContent = `Install AI Engine (~${data.ai_engine_download_gb || 2} GB)`;
        stemEls.installBtn.disabled = false;
      }
      if (state.stemsInstallTimer) {
        clearInterval(state.stemsInstallTimer);
        state.stemsInstallTimer = null;
      }
    }
    if (data.ai_engine_installed && state.stemsInstallTimer) {
      clearInterval(state.stemsInstallTimer);
      state.stemsInstallTimer = null;
    }
  } catch {
    stemEls.engineBadge.textContent = "Preview mode";
  }
}

stemEls.installBtn?.addEventListener("click", async () => {
  if (!window.confirm("Download and install the optional PyTorch + Demucs AI stem engine (~2 GB one-time download into a private folder)?")) {
    return;
  }
  try {
    stemEls.installBtn.disabled = true;
    const res = await fetch("/api/stems/engine/install", { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast("Started Demucs AI engine install (~2 GB).");
    await loadStemsEngine();
  } catch (err) {
    stemEls.installBtn.disabled = false;
    showToast(`Could not start AI install: ${err.message}`);
  }
});

async function loadStemsProjects() {
  if (!stemEls.projectsList) return;
  try {
    const res = await fetch("/api/stems/projects");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const list = await res.json();
    state.stemsProjects = list;
    if (els.stemsCount) {
      els.stemsCount.textContent = String(list.length);
      els.stemsCount.hidden = list.length === 0;
    }
    renderStemsProjects();
  } catch {
    // Ignore preview errors
  }
}

function renderStemsProjects() {
  if (!stemEls.projectsList) return;
  const list = state.stemsProjects || [];
  stemEls.projectsList.innerHTML = "";
  if (stemEls.projectsEmpty) stemEls.projectsEmpty.hidden = list.length > 0;
  const frag = document.createDocumentFragment();
  list.forEach((proj) => {
    const li = document.createElement("li");
    li.className = "stems-project-row";

    const meta = document.createElement("div");
    meta.className = "stems-project-meta";
    const t = document.createElement("strong");
    t.textContent = `${proj.artist ? `${proj.artist} — ` : ""}${proj.title}`;
    const s = document.createElement("span");
    s.className = "mono-meta";
    s.textContent = `${proj.stem_count} stems · ${proj.output_format.toUpperCase()} · ${proj.engine_used}`;
    meta.append(t, s);

    const acts = document.createElement("div");
    acts.className = "stems-project-actions";
    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.className = "btn btn-secondary btn-sm";
    loadBtn.textContent = "Load in Mixer";
    loadBtn.addEventListener("click", () => loadProjectIntoMixer(proj));
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-ghost btn-sm btn-danger-outline";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", async () => {
      if (!window.confirm(`Delete stem project "${proj.title}"?`)) return;
      try {
        const res = await fetch(`/api/stems/projects/${encodeURIComponent(proj.id)}`, { method: "DELETE" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        if (state.stemsActiveProject?.id === proj.id) {
          stemMixer.stop();
          state.stemsActiveProject = null;
          if (stemEls.mixerCard) stemEls.mixerCard.hidden = true;
        }
        await loadStemsProjects();
        showToast("Stem project deleted.");
      } catch (err) {
        showToast(`Could not delete project: ${err.message}`);
      }
    });
    acts.append(loadBtn, delBtn);
    li.append(meta, acts);
    frag.append(li);
  });
  stemEls.projectsList.append(frag);
}

async function loadProjectIntoMixer(proj) {
  if (!stemEls.mixerCard) return;
  state.stemsActiveProject = proj;
  state.stemsActivePreset = "all";
  stemEls.mixerCard.hidden = false;
  stemEls.mixerTitle.textContent = `${proj.artist ? `${proj.artist} — ` : ""}${proj.title}`;
  stemEls.mixerMeta.textContent = `Loading ${proj.stems.length} synchronized stems (${proj.engine_used})…`;
  stemEls.exportResult.textContent = "";
  renderStemLanes(proj);
  try {
    await stemMixer.loadProject(
      proj,
      (relPath) => `/api/stems/audio?path=${encodeURIComponent(relPath)}`,
      (done, total) => {
        stemEls.mixerMeta.textContent = `Decoding stem ${done}/${total}…`;
      }
    );
    stemEls.mixerMeta.textContent = `${proj.stems.length} stems · ${proj.output_format.toUpperCase()} · ${proj.engine_used}`;
    syncStemMixerUI();
  } catch (err) {
    stemEls.mixerMeta.textContent = `Could not decode stems: ${err.message}`;
  }
}

function renderStemLanes(proj) {
  if (!stemEls.lanes || !proj) return;
  stemEls.lanes.innerHTML = "";
  const frag = document.createDocumentFragment();
  proj.stems.forEach((stem) => {
    const meta = STEM_META[stem.name] || { label: stem.label, color: "#06b6d4", soft: "rgba(6,182,212,0.14)" };
    const lane = document.createElement("div");
    lane.className = "stem-lane";
    lane.dataset.stemName = stem.name;
    lane.style.setProperty("--stem-color", meta.color);

    const labelBox = document.createElement("div");
    labelBox.className = "stem-lane-label";
    const strong = document.createElement("strong");
    strong.textContent = meta.label || stem.label;
    const sub = document.createElement("span");
    sub.className = "mono-meta";
    sub.textContent = formatBytes(stem.file_size_bytes);
    labelBox.append(strong, sub);

    const btns = document.createElement("div");
    btns.className = "stem-lane-btns";
    const muteBtn = document.createElement("button");
    muteBtn.type = "button";
    muteBtn.className = "stem-toggle-btn";
    muteBtn.dataset.role = "mute";
    muteBtn.textContent = "M";
    muteBtn.title = `Mute ${meta.label}`;
    muteBtn.setAttribute("aria-pressed", "false");
    muteBtn.addEventListener("click", () => {
      state.stemsActivePreset = "";
      stemMixer.toggleMute(stem.name);
    });
    const soloBtn = document.createElement("button");
    soloBtn.type = "button";
    soloBtn.className = "stem-toggle-btn";
    soloBtn.dataset.role = "solo";
    soloBtn.textContent = "S";
    soloBtn.title = `Solo ${meta.label}`;
    soloBtn.setAttribute("aria-pressed", "false");
    soloBtn.addEventListener("click", () => {
      state.stemsActivePreset = "";
      stemMixer.toggleSolo(stem.name);
    });
    btns.append(muteBtn, soloBtn);

    const fader = document.createElement("input");
    fader.type = "range";
    fader.className = "studio-slider stem-fader";
    fader.min = "0";
    fader.max = "150";
    fader.value = "100";
    fader.dataset.role = "fader";
    fader.setAttribute("aria-label", `${meta.label} volume`);
    syncSliderVisual(fader);

    const pct = document.createElement("span");
    pct.className = "mono-meta";
    pct.dataset.role = "pct";
    pct.textContent = "100%";

    fader.addEventListener("input", () => {
      syncSliderVisual(fader);
      pct.textContent = `${fader.value}%`;
      stemMixer.setGain(stem.name, Number(fader.value) / 100);
    });

    const saveLink = document.createElement("a");
    saveLink.className = "btn btn-ghost btn-sm";
    saveLink.href = `/api/stems/audio?path=${encodeURIComponent(stem.rel_path)}`;
    saveLink.download = `${proj.title} - ${stem.label}.${proj.output_format}`;
    saveLink.textContent = "Save";

    lane.append(labelBox, btns, fader, pct, saveLink);
    frag.append(lane);
  });
  stemEls.lanes.append(frag);
}

function syncStemMixerUI() {
  if (stemEls.playBtn) stemEls.playBtn.textContent = stemMixer.playing ? "Pause Mix" : "Play Mix";
  stemEls.presetBtns.forEach((btn) => {
    btn.setAttribute("aria-pressed", String(btn.dataset.stemPreset === state.stemsActivePreset));
  });
  if (!stemEls.lanes) return;
  stemEls.lanes.querySelectorAll(".stem-lane").forEach((lane) => {
    const name = lane.dataset.stemName;
    const t = stemMixer.tracks.get(name);
    if (!t) return;
    const eff = stemMixer.getEffectiveGain(t);
    lane.classList.toggle("is-muted", eff <= 0.001);
    const muteBtn = lane.querySelector('[data-role="mute"]');
    const soloBtn = lane.querySelector('[data-role="solo"]');
    const fader = lane.querySelector('[data-role="fader"]');
    const pct = lane.querySelector('[data-role="pct"]');
    if (muteBtn) {
      muteBtn.classList.toggle("is-mute-on", t.muted);
      muteBtn.setAttribute("aria-pressed", String(t.muted));
    }
    if (soloBtn) {
      soloBtn.classList.toggle("is-solo-on", t.solo);
      soloBtn.setAttribute("aria-pressed", String(t.solo));
    }
    if (fader && document.activeElement !== fader) {
      fader.value = String(Math.round(t.gain * 100));
      syncSliderVisual(fader);
    }
    if (pct) pct.textContent = `${Math.round(t.gain * 100)}%`;
  });
}

stemEls.presetBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.stemPreset;
    if (!MIX_PRESETS[key]) return;
    state.stemsActivePreset = key;
    stemMixer.applyPreset(key);
  });
});

stemEls.playBtn?.addEventListener("click", () => {
  if (stemMixer.playing) {
    stemMixer.pause();
  } else {
    stopDemoPlayback();
    els.mpAudio.pause();
    stemMixer.play();
  }
});
stemEls.stopBtn?.addEventListener("click", () => stemMixer.stop());
stemEls.seek?.addEventListener("input", () => {
  syncSliderVisual(stemEls.seek);
  const target = (Number(stemEls.seek.value) / 100) * stemMixer.duration;
  stemMixer.seek(target);
});
syncSliderVisual(stemEls.seek);

stemEls.exportBtn?.addEventListener("click", async () => {
  const proj = state.stemsActiveProject;
  if (!proj) return;
  const presetLabel = MIX_PRESETS[state.stemsActivePreset]?.label || "Custom Mix";
  const fmt = stemEls.exportFormat?.value || "wav";
  stemEls.exportBtn.disabled = true;
  stemEls.exportResult.textContent = "Rendering mix via FFmpeg…";
  try {
    const res = await fetch("/api/stems/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: proj.id,
        gains: stemMixer.getEffectiveGains(),
        preset_name: presetLabel,
        output_format: fmt,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    stemEls.exportResult.innerHTML = "";
    const link = document.createElement("a");
    link.href = `/api/stems/audio?path=${encodeURIComponent(data.rel_path)}`;
    link.download = data.filename;
    link.textContent = `Saved ${data.filename} (${formatBytes(data.file_size_bytes)}) — Download`;
    stemEls.exportResult.append(link);
    showToast(`Exported ${data.filename}`);
  } catch (err) {
    stemEls.exportResult.textContent = `Export failed: ${err.message}`;
  } finally {
    stemEls.exportBtn.disabled = false;
  }
});

stemEls.form?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    engine: stemEls.engineSelect?.value || "auto",
    stem_count: Number(stemEls.countSelect?.value || 4),
    output_format: stemEls.formatSelect?.value || "wav",
  };
  if (state.stemsSourceMode === "library") {
    const rel = stemEls.trackSelect?.value || "";
    if (!rel) {
      showToast("Select a library track or switch to YouTube / Spotify URL.");
      return;
    }
    payload.rel_path = rel;
  } else {
    const url = (stemEls.urlInput?.value || "").trim();
    if (!url) {
      showToast("Paste a YouTube or Spotify URL.");
      return;
    }
    payload.url = url;
  }

  stemEls.separateBtn.disabled = true;
  stemEls.progressCard.hidden = false;
  stemEls.progressLabel.textContent = "Queueing separation…";
  stemEls.progressPct.textContent = "5%";
  stemEls.progressFill.style.width = "5%";

  try {
    const res = await fetch("/api/stems/separate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const job = await res.json();
    if (!res.ok) throw new Error(job.detail || `HTTP ${res.status}`);
    if (state.stemsJobTimer) clearInterval(state.stemsJobTimer);

    const poll = async () => {
      try {
        const jr = await fetch(`/api/stems/jobs/${encodeURIComponent(job.job_id)}`);
        if (!jr.ok) return;
        const status = await jr.json();
        stemEls.progressLabel.textContent = status.stage_label || status.status;
        stemEls.progressPct.textContent = `${status.progress}%`;
        stemEls.progressFill.style.width = `${status.progress}%`;
        if (status.status === "completed") {
          clearInterval(state.stemsJobTimer);
          state.stemsJobTimer = null;
          stemEls.separateBtn.disabled = false;
          await loadStemsProjects();
          if (status.project) {
            await loadProjectIntoMixer(status.project);
          }
          showToast("Stems ready in mixer!");
        } else if (status.status === "error") {
          clearInterval(state.stemsJobTimer);
          state.stemsJobTimer = null;
          stemEls.separateBtn.disabled = false;
          stemEls.progressLabel.textContent = status.error || "Separation failed";
          showToast(`Stem separation failed: ${status.error || "error"}`);
        }
      } catch {
        // Keep polling briefly
      }
    };
    state.stemsJobTimer = setInterval(poll, 850);
    await poll();
  } catch (err) {
    stemEls.separateBtn.disabled = false;
    stemEls.progressLabel.textContent = err.message || "Could not start separation";
    showToast(`Stem separation error: ${err.message}`);
  }
});

stemEls.refreshBtn?.addEventListener("click", () => {
  loadStemsProjects();
  loadStemsEngine();
});

function initStemStudioView() {
  loadStemsEngine();
  loadStemsProjects();
  if (!state.folderLib) loadFoldersLibrary();
  else populateStemsTrackSelect();
}

function openStemStudioForTrack(relPath) {
  setStemsSourceMode("library");
  switchView("stems");
  if (stemEls.trackSelect && relPath) {
    const ensure = () => {
      if ([...stemEls.trackSelect.options].some((o) => o.value === relPath)) {
        stemEls.trackSelect.value = relPath;
      }
    };
    ensure();
    setTimeout(ensure, 300);
  }
}

bootstrap();
