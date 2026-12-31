/**
 * NeedleDrop Stem Studio — Synchronized Multi-Stem Web Audio Mixer Controller.
 */

export const STEM_META = {
  vocals: { label: "Vocals", color: "#e8623a", soft: "rgba(232, 98, 58, 0.14)" },
  drums: { label: "Drums", color: "#f59e0b", soft: "rgba(245, 158, 11, 0.14)" },
  bass: { label: "Bass", color: "#3b82f6", soft: "rgba(59, 130, 246, 0.14)" },
  guitar: { label: "Guitar", color: "#10b981", soft: "rgba(16, 185, 129, 0.14)" },
  piano: { label: "Piano", color: "#a855f7", soft: "rgba(168, 85, 247, 0.14)" },
  other: { label: "Other / Synth", color: "#06b6d4", soft: "rgba(6, 182, 212, 0.14)" },
};

export const MIX_PRESETS = {
  all: { label: "All Stems", gains: () => 1.0 },
  karaoke: { label: "Karaoke", gains: (name) => (name === "vocals" ? 0.0 : 1.0) },
  acapella: { label: "Acapella", gains: (name) => (name === "vocals" ? 1.0 : 0.0) },
  drums_bass: {
    label: "Drums + Bass",
    gains: (name) => (name === "drums" || name === "bass" ? 1.0 : 0.0),
  },
};

export class StemMixerController {
  constructor({ onStateChange, onTimeUpdate } = {}) {
    this.ctx = null;
    this.masterGain = null;
    this.project = null;
    this.tracks = new Map(); // name -> { info, buffer, gain, muted, solo, node, gainNode }
    this.playing = false;
    this.duration = 0;
    this.offsetSec = 0;
    this.startedAt = 0;
    this.timer = null;
    this.abortCtrl = null;
    this.masterVolume = 0.9;
    this.onStateChange = onStateChange || (() => {});
    this.onTimeUpdate = onTimeUpdate || (() => {});
  }

  ensureContext() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) throw new Error("Web Audio API is not available in this browser.");
      this.ctx = new AudioCtx();
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = this.masterVolume;
      this.masterGain.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  async loadProject(project, audioUrlBuilder, onProgress) {
    this.stop();
    if (this.abortCtrl) this.abortCtrl.abort();
    this.abortCtrl = new AbortController();
    const { signal } = this.abortCtrl;

    this.project = project;
    this.tracks.clear();
    this.duration = 0;
    this.offsetSec = 0;

    if (!project || !project.stems?.length) {
      this.onStateChange();
      return;
    }

    const ctx = this.ensureContext();
    const total = project.stems.length;
    let done = 0;

    for (const stem of project.stems) {
      const url = audioUrlBuilder(stem.rel_path);
      const res = await fetch(url, { signal });
      if (!res.ok) throw new Error(`Could not load ${stem.label} stem (HTTP ${res.status})`);
      const arr = await res.arrayBuffer();
      if (signal.aborted) return;
      const buffer = await ctx.decodeAudioData(arr.slice(0));
      if (signal.aborted) return;
      this.tracks.set(stem.name, {
        info: stem,
        buffer,
        gain: 1.0,
        muted: false,
        solo: false,
        node: null,
        gainNode: null,
      });
      if (buffer.duration > this.duration) this.duration = buffer.duration;
      done += 1;
      onProgress?.(done, total, stem);
    }
    this.onStateChange();
    this.onTimeUpdate(0, this.duration);
  }

  isAnySolo() {
    for (const t of this.tracks.values()) {
      if (t.solo) return true;
    }
    return false;
  }

  getEffectiveGain(track) {
    const anySolo = this.isAnySolo();
    if (anySolo) return track.solo && !track.muted ? track.gain : 0;
    return track.muted ? 0 : track.gain;
  }

  getEffectiveGains() {
    const out = {};
    for (const [name, track] of this.tracks.entries()) {
      out[name] = Number(this.getEffectiveGain(track).toFixed(3));
    }
    return out;
  }

  syncGainNodes() {
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    for (const track of this.tracks.values()) {
      if (track.gainNode) {
        track.gainNode.gain.setTargetAtTime(this.getEffectiveGain(track), now, 0.015);
      }
    }
  }

  setGain(name, value) {
    const t = this.tracks.get(name);
    if (!t) return;
    t.gain = Math.max(0, Math.min(1.5, Number(value) || 0));
    this.syncGainNodes();
  }

  toggleMute(name) {
    const t = this.tracks.get(name);
    if (!t) return;
    t.muted = !t.muted;
    this.syncGainNodes();
    this.onStateChange();
  }

  toggleSolo(name) {
    const t = this.tracks.get(name);
    if (!t) return;
    t.solo = !t.solo;
    this.syncGainNodes();
    this.onStateChange();
  }

  applyPreset(presetId) {
    const preset = MIX_PRESETS[presetId];
    if (!preset) return;
    for (const [name, track] of this.tracks.entries()) {
      const g = preset.gains(name);
      track.solo = false;
      track.muted = g <= 0.001;
      track.gain = g > 0.001 ? g : 1.0;
    }
    this.syncGainNodes();
    this.onStateChange();
  }

  setMasterVolume(vol) {
    this.masterVolume = Math.max(0, Math.min(1, Number(vol) || 0));
    if (this.masterGain && this.ctx) {
      this.masterGain.gain.setTargetAtTime(this.masterVolume, this.ctx.currentTime, 0.015);
    }
  }

  play() {
    if (!this.tracks.size || this.playing) return;
    const ctx = this.ensureContext();
    if (this.offsetSec >= this.duration - 0.05) this.offsetSec = 0;

    const startAt = ctx.currentTime + 0.03;
    for (const track of this.tracks.values()) {
      const src = ctx.createBufferSource();
      src.buffer = track.buffer;
      const gNode = ctx.createGain();
      gNode.gain.value = this.getEffectiveGain(track);
      src.connect(gNode);
      gNode.connect(this.masterGain);
      const offset = Math.min(this.offsetSec, Math.max(0, track.buffer.duration - 0.01));
      src.start(startAt, offset);
      track.node = src;
      track.gainNode = gNode;
    }

    this.startedAt = startAt - this.offsetSec;
    this.playing = true;
    this.onStateChange();
    this.startTimer();
  }

  startTimer() {
    this.stopTimer();
    this.timer = setInterval(() => {
      if (!this.playing || !this.ctx) return;
      const cur = Math.max(0, this.ctx.currentTime - this.startedAt);
      if (cur >= this.duration) {
        this.offsetSec = 0;
        this.stopNodes();
        this.playing = false;
        this.stopTimer();
        this.onTimeUpdate(0, this.duration);
        this.onStateChange();
        return;
      }
      this.offsetSec = cur;
      this.onTimeUpdate(cur, this.duration);
    }, 120);
  }

  stopTimer() {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  stopNodes() {
    for (const track of this.tracks.values()) {
      if (track.node) {
        try {
          track.node.stop();
          track.node.disconnect();
        } catch {
          // Already stopped
        }
        track.node = null;
      }
      if (track.gainNode) {
        try {
          track.gainNode.disconnect();
        } catch {
          // Already disconnected
        }
        track.gainNode = null;
      }
    }
  }

  pause() {
    if (!this.playing) return;
    if (this.ctx) {
      this.offsetSec = Math.max(0, Math.min(this.duration, this.ctx.currentTime - this.startedAt));
    }
    this.stopNodes();
    this.playing = false;
    this.stopTimer();
    this.onStateChange();
  }

  stop() {
    this.stopNodes();
    this.playing = false;
    this.offsetSec = 0;
    this.stopTimer();
    this.onTimeUpdate(0, this.duration);
    this.onStateChange();
  }

  seek(sec) {
    const clamped = Math.max(0, Math.min(this.duration, Number(sec) || 0));
    const wasPlaying = this.playing;
    if (wasPlaying) this.stopNodes();
    this.offsetSec = clamped;
    this.playing = false;
    this.stopTimer();
    this.onTimeUpdate(clamped, this.duration);
    if (wasPlaying) this.play();
  }

  getCurrentTime() {
    if (this.playing && this.ctx) {
      return Math.max(0, Math.min(this.duration, this.ctx.currentTime - this.startedAt));
    }
    return this.offsetSec;
  }

  destroy() {
    this.stop();
    if (this.abortCtrl) this.abortCtrl.abort();
    if (this.ctx) {
      this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}
