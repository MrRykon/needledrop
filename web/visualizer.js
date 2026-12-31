/**
 * NeedleDrop Studio Audio Engine & 2000s PC Media Player Visualizers.
 * Provides lazy Web Audio 5-band graphic EQ + FFT analyser + 4 reactive light-show presets.
 */

export const EQ_BANDS = [
  { freq: 60, type: "lowshelf", label: "60 Hz", short: "Sub" },
  { freq: 230, type: "peaking", label: "230 Hz", short: "Bass", Q: 1.1 },
  { freq: 910, type: "peaking", label: "910 Hz", short: "Mid", Q: 1.1 },
  { freq: 3600, type: "peaking", label: "3.6 kHz", short: "Pres", Q: 1.1 },
  { freq: 14000, type: "highshelf", label: "14 kHz", short: "Air" },
];

export const EQ_PRESETS = {
  flat: { label: "Flat", gains: [0, 0, 0, 0, 0] },
  bass: { label: "Bass Boost", gains: [6.5, 4.5, 0, 1.0, 1.5] },
  vocal: { label: "Vocal", gains: [-2.0, 0.5, 4.5, 3.5, 1.0] },
  electronic: { label: "Electronic", gains: [5.5, 3.0, -1.5, 3.0, 5.0] },
  acoustic: { label: "Acoustic", gains: [3.0, 1.5, 2.0, 2.5, 3.5] },
  late_night: { label: "Late Night", gains: [2.5, 1.0, -1.0, -2.5, -4.0] },
};

export const VISUALIZER_PRESETS = [
  { id: "alchemy", label: "Alchemy", desc: "Glowing fluid ribbons & mirrored petals" },
  { id: "battery", label: "Battery", desc: "Plasma orbs, shockwave rings & arcs" },
  { id: "bars", label: "Bars & Peaks", desc: "64-band rainbow spectrum with peak caps" },
  { id: "ambience", label: "Ambience", desc: "Kaleidoscopic MilkDrop harmonic tunnel" },
];

const FFT_SIZE = 2048;
const AUTO_CYCLE_MS = 14000;

export class StudioAudioEngine {
  constructor(audioEl, canvasEl) {
    this.audioEl = audioEl;
    this.canvas = canvasEl;
    this.ctx2d = canvasEl ? canvasEl.getContext("2d") : null;

    this.audioCtx = null;
    this.sourceNode = null;
    this.filters = [];
    this.analyser = null;
    this.freqData = new Uint8Array(FFT_SIZE / 2);
    this.waveData = new Uint8Array(FFT_SIZE / 2);
    this.eqGains = [0, 0, 0, 0, 0];

    this.preset = "alchemy";
    this.autoCycle = false;
    this.demoMode = false;
    this.isPlaying = false;
    this.running = false;
    this.rafId = null;
    this.lastCycleAt = performance.now();
    this.startTime = performance.now();
    this.phase = 0;
    this.peakCaps = new Float32Array(64);
    this.peakHold = new Float32Array(64);
    this.particles = Array.from({ length: 48 }, (_, i) => ({
      angle: (i / 48) * Math.PI * 2,
      radius: 0.08 + ((i * 37) % 100) / 140,
      speed: 0.002 + ((i * 19) % 10) * 0.00045,
      size: 1.2 + (i % 4) * 0.65,
      hueOffset: (i * 23) % 360,
    }));

    this.width = 960;
    this.height = 420;
    this.dpr = 1;
    this.onPresetChange = null;
    this.reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ?? false;
    this.resizeObserver = null;

    if (this.canvas && typeof ResizeObserver !== "undefined") {
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(this.canvas);
    }
    this.resize();
  }

  ensureAudioGraph() {
    if (this.audioCtx || !this.audioEl) return;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    try {
      const ctx = new AudioCtx();
      const source = ctx.createMediaElementSource(this.audioEl);
      const filters = EQ_BANDS.map((band) => {
        const f = ctx.createBiquadFilter();
        f.type = band.type;
        f.frequency.value = band.freq;
        if (band.Q) f.Q.value = band.Q;
        f.gain.value = 0;
        return f;
      });
      const analyser = ctx.createAnalyser();
      analyser.fftSize = FFT_SIZE;
      analyser.smoothingTimeConstant = 0.82;

      let prev = source;
      for (const f of filters) {
        prev.connect(f);
        prev = f;
      }
      prev.connect(analyser);
      analyser.connect(ctx.destination);

      this.audioCtx = ctx;
      this.sourceNode = source;
      this.filters = filters;
      this.analyser = analyser;
      this.freqData = new Uint8Array(analyser.frequencyBinCount);
      this.waveData = new Uint8Array(analyser.frequencyBinCount);
      this.setEqGains(this.eqGains);
    } catch {
      // Fallback gracefully to direct HTMLAudio playback if graph cannot attach
    }
  }

  resumeContext() {
    this.ensureAudioGraph();
    if (this.audioCtx && this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(() => {});
    }
  }

  setEqBand(index, gainDb) {
    const clamped = Math.max(-12, Math.min(12, Number(gainDb) || 0));
    this.eqGains[index] = clamped;
    const filter = this.filters[index];
    if (filter && this.audioCtx) {
      filter.gain.setTargetAtTime(clamped, this.audioCtx.currentTime, 0.025);
    }
  }

  setEqGains(gains) {
    if (!Array.isArray(gains)) return;
    gains.slice(0, EQ_BANDS.length).forEach((g, idx) => this.setEqBand(idx, g));
  }

  setPreset(presetId) {
    if (!VISUALIZER_PRESETS.some((p) => p.id === presetId)) return;
    this.preset = presetId;
    this.lastCycleAt = performance.now();
    if (this.ctx2d) {
      this.ctx2d.fillStyle = "#07080e";
      this.ctx2d.fillRect(0, 0, this.width, this.height);
    }
    this.onPresetChange?.(presetId);
    if (!this.running) this.renderSingleFrame();
  }

  cyclePreset() {
    const idx = VISUALIZER_PRESETS.findIndex((p) => p.id === this.preset);
    const next = VISUALIZER_PRESETS[(idx + 1) % VISUALIZER_PRESETS.length];
    this.setPreset(next.id);
    return next;
  }

  setAutoCycle(enabled) {
    this.autoCycle = Boolean(enabled);
    this.lastCycleAt = performance.now();
  }

  setDemoMode(enabled) {
    this.demoMode = Boolean(enabled);
  }

  setPlaying(enabled) {
    this.isPlaying = Boolean(enabled);
    if (this.isPlaying) this.resumeContext();
  }

  resize() {
    if (!this.canvas || !this.ctx2d) return;
    const rect = this.canvas.getBoundingClientRect();
    const w = Math.max(300, Math.round(rect.width || this.canvas.clientWidth || 960));
    const h = Math.max(220, Math.round(rect.height || this.canvas.clientHeight || 420));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (this.canvas.width !== Math.round(w * dpr) || this.canvas.height !== Math.round(h * dpr)) {
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
    }
    this.width = w;
    this.height = h;
    this.dpr = dpr;
    this.ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!this.running) this.renderSingleFrame();
  }

  start() {
    if (this.running || !this.ctx2d) return;
    this.running = true;
    this.lastCycleAt = performance.now();
    this.resize();
    if (this.reducedMotion) {
      this.renderSingleFrame();
      this.running = false;
      return;
    }
    const tick = (now) => {
      if (!this.running) return;
      if (this.autoCycle && this.isPlaying && now - this.lastCycleAt >= AUTO_CYCLE_MS) {
        this.cyclePreset();
      }
      this.drawFrame((now - this.startTime) / 1000);
      this.rafId = requestAnimationFrame(tick);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  stop() {
    this.running = false;
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  renderSingleFrame() {
    if (!this.ctx2d) return;
    this.ctx2d.fillStyle = "#07080e";
    this.ctx2d.fillRect(0, 0, this.width, this.height);
    this.drawFrame(2.4);
  }

  sampleAudio(t) {
    let realEnergy = 0;
    if (this.analyser && this.isPlaying && !this.demoMode) {
      this.analyser.getByteFrequencyData(this.freqData);
      this.analyser.getByteTimeDomainData(this.waveData);
      for (let i = 0; i < 64; i += 2) realEnergy += this.freqData[i];
      realEnergy /= 32 * 255;
    }

    const useSynth = this.demoMode || !this.analyser || realEnergy < 0.008;
    if (useSynth) {
      const amp = this.isPlaying ? 1.0 : 0.38;
      const n = this.freqData.length;
      const beat = Math.pow(0.5 + 0.5 * Math.sin(t * 2.1 * Math.PI * 0.5), 3);
      for (let i = 0; i < n; i++) {
        const norm = i / n;
        const bass = Math.exp(-norm * 9.5) * (0.55 + 0.45 * beat);
        const mid = Math.exp(-Math.pow((norm - 0.16) * 8, 2)) * (0.45 + 0.38 * Math.sin(t * 3.1 + i * 0.09));
        const hi = Math.exp(-Math.pow((norm - 0.45) * 6, 2)) * (0.28 + 0.25 * Math.cos(t * 5.2 - i * 0.14));
        const ripple = 0.08 * Math.sin(t * 4.3 + norm * 22);
        const val = Math.max(0.02, Math.min(1, (bass + mid + hi + ripple) * amp));
        this.freqData[i] = Math.round(val * 255);

        const wv =
          Math.sin(norm * Math.PI * 8 + t * 5.2) * (0.3 + 0.32 * beat) +
          Math.sin(norm * Math.PI * 18 - t * 3.7) * 0.16 +
          Math.cos(norm * Math.PI * 3 + t * 2.1) * 0.18;
        this.waveData[i] = Math.round(128 + wv * 72 * amp);
      }
    }

    let bassSum = 0;
    let midSum = 0;
    let highSum = 0;
    for (let i = 0; i < 12; i++) bassSum += this.freqData[i];
    for (let i = 12; i < 96; i++) midSum += this.freqData[i];
    for (let i = 96; i < 240; i++) highSum += this.freqData[i];
    return {
      bass: bassSum / (12 * 255),
      mid: midSum / (84 * 255),
      high: highSum / (144 * 255),
    };
  }

  drawFrame(t) {
    const ctx = this.ctx2d;
    if (!ctx) return;
    const energy = this.sampleAudio(t);
    this.phase += (this.isPlaying ? 0.018 : 0.006) + energy.bass * 0.022;

    if (this.preset === "alchemy") this.drawAlchemy(ctx, t, energy);
    else if (this.preset === "battery") this.drawBattery(ctx, t, energy);
    else if (this.preset === "bars") this.drawBars(ctx, t, energy);
    else this.drawAmbience(ctx, t, energy);
  }

  drawAlchemy(ctx, t, energy) {
    const { width: w, height: h } = this;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const baseR = Math.min(w, h) * (0.22 + energy.bass * 0.11);

    // Phosphor persistence trail (2000s Windows Media Player Alchemy vibe)
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "rgba(7, 8, 14, 0.16)";
    ctx.fillRect(0, 0, w, h);

    // Soft radial ambient glow behind ribbons
    const bgHue = (t * 28 + energy.mid * 90) % 360;
    const bgGrad = ctx.createRadialGradient(cx, cy, 8, cx, cy, Math.max(w, h) * 0.58);
    bgGrad.addColorStop(0, `hsla(${bgHue}, 95%, 58%, ${0.22 + energy.bass * 0.2})`);
    bgGrad.addColorStop(0.45, `hsla(${(bgHue + 65) % 360}, 90%, 42%, ${0.09 + energy.mid * 0.08})`);
    bgGrad.addColorStop(1, "rgba(7, 8, 14, 0)");
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    ctx.save();
    ctx.translate(cx, cy);
    ctx.globalCompositeOperation = "lighter";

    const layers = 5;
    for (let l = 0; l < layers; l++) {
      const hue = (bgHue + l * 46 + this.phase * 30) % 360;
      const rot = this.phase * (l % 2 === 0 ? 0.6 : -0.45) + l * 0.42;
      ctx.save();
      ctx.rotate(rot);
      ctx.beginPath();
      const steps = 96;
      for (let i = 0; i <= steps; i++) {
        const theta = (i / steps) * Math.PI * 2;
        const bin = Math.floor((i / steps) * 110);
        const f = this.freqData[bin] / 255;
        const petal = Math.sin(theta * (3 + l) + t * (1.2 + l * 0.25)) * (0.28 + energy.mid * 0.36);
        const r = baseR * (0.65 + l * 0.17) * (1 + petal * 0.55 + f * 0.62);
        const x = Math.cos(theta) * r;
        const y = Math.sin(theta) * r * (0.68 + 0.25 * Math.cos(theta * 2 - t));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = `hsla(${hue}, 100%, ${58 + l * 4}%, ${0.42 + energy.bass * 0.32})`;
      ctx.lineWidth = 2.1 + energy.bass * 2.4;
      ctx.stroke();
      ctx.fillStyle = `hsla(${(hue + 20) % 360}, 95%, 52%, ${0.045 + energy.bass * 0.04})`;
      ctx.fill();
      ctx.restore();
    }

    // Center pulsing prism core
    const coreGrad = ctx.createRadialGradient(0, 0, 2, 0, 0, baseR * 0.55);
    coreGrad.addColorStop(0, `hsla(${(bgHue + 180) % 360}, 100%, 88%, ${0.55 + energy.bass * 0.35})`);
    coreGrad.addColorStop(0.5, `hsla(${bgHue}, 100%, 60%, 0.22)`);
    coreGrad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 0.55, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  drawBattery(ctx, t, energy) {
    const { width: w, height: h } = this;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const maxR = Math.min(w, h) * 0.44;

    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "rgba(6, 7, 13, 0.22)";
    ctx.fillRect(0, 0, w, h);

    ctx.save();
    ctx.translate(cx, cy);
    ctx.globalCompositeOperation = "lighter";

    const baseHue = (185 + t * 34 + energy.bass * 70) % 360;

    // Electric radial plasma rays
    const rays = 40;
    for (let i = 0; i < rays; i++) {
      const a = (i / rays) * Math.PI * 2 + this.phase * 0.35;
      const bin = (i * 3) % 120;
      const amp = this.freqData[bin] / 255;
      const inner = maxR * 0.22;
      const outer = maxR * (0.42 + amp * 0.72 + energy.bass * 0.18);
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * inner, Math.sin(a) * inner);
      ctx.lineTo(Math.cos(a) * outer, Math.sin(a) * outer);
      ctx.strokeStyle = `hsla(${(baseHue + i * 7) % 360}, 100%, 62%, ${0.22 + amp * 0.55})`;
      ctx.lineWidth = 1.6 + amp * 3.2;
      ctx.stroke();
    }

    // Concentric shockwave rings
    for (let rIdx = 0; rIdx < 4; rIdx++) {
      const pulse = ((t * 0.75 + rIdx * 0.25) % 1);
      const radius = maxR * (0.14 + pulse * 0.92);
      const alpha = (1 - pulse) * (0.45 + energy.bass * 0.4);
      ctx.beginPath();
      ctx.arc(0, 0, radius, 0, Math.PI * 2);
      ctx.strokeStyle = `hsla(${(baseHue + rIdx * 55) % 360}, 100%, 68%, ${alpha})`;
      ctx.lineWidth = 2.5 + energy.bass * 3.0;
      ctx.stroke();
    }

    // Orbiting plasma orbs
    const orbCount = 6;
    for (let i = 0; i < orbCount; i++) {
      const ang = this.phase * (i % 2 === 0 ? 1.3 : -1.1) + (i / orbCount) * Math.PI * 2;
      const dist = maxR * (0.36 + 0.26 * Math.sin(t * 2 + i) + energy.mid * 0.14);
      const ox = Math.cos(ang) * dist;
      const oy = Math.sin(ang) * dist * 0.72;
      const orbR = 16 + energy.bass * 24 + (i % 3) * 6;
      const g = ctx.createRadialGradient(ox, oy, 1, ox, oy, orbR);
      const h2 = (baseHue + i * 60) % 360;
      g.addColorStop(0, `hsla(${h2}, 100%, 92%, 0.95)`);
      g.addColorStop(0.35, `hsla(${h2}, 100%, 60%, 0.55)`);
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(ox, oy, orbR, 0, Math.PI * 2);
      ctx.fill();
    }

    // Center white-hot battery sphere
    const cR = maxR * (0.2 + energy.bass * 0.13);
    const cg = ctx.createRadialGradient(0, 0, 2, 0, 0, cR);
    cg.addColorStop(0, "#ffffff");
    cg.addColorStop(0.4, `hsla(${baseHue}, 100%, 65%, 0.85)`);
    cg.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = cg;
    ctx.beginPath();
    ctx.arc(0, 0, cR, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  drawBars(ctx, t, energy) {
    const { width: w, height: h } = this;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "rgba(8, 9, 15, 0.36)";
    ctx.fillRect(0, 0, w, h);

    // Subtle vintage CRT scan horizon glow
    const horizonY = h * 0.73;
    const glowGrad = ctx.createLinearGradient(0, horizonY - 120, 0, h);
    glowGrad.addColorStop(0, "rgba(0,0,0,0)");
    glowGrad.addColorStop(0.65, `hsla(${(t * 24) % 360}, 90%, 45%, ${0.14 + energy.bass * 0.14})`);
    glowGrad.addColorStop(1, "rgba(6, 7, 13, 0.95)");
    ctx.fillStyle = glowGrad;
    ctx.fillRect(0, horizonY - 120, w, h - (horizonY - 120));

    const bars = 64;
    const gap = Math.max(2, w * 0.004);
    const padX = Math.max(16, w * 0.04);
    const usableW = w - padX * 2;
    const barW = Math.max(3, (usableW - gap * (bars - 1)) / bars);
    const maxBarH = horizonY - h * 0.12;

    for (let i = 0; i < bars; i++) {
      // Logarithmic-ish bin distribution
      const binIdx = Math.min(
        this.freqData.length - 1,
        Math.floor(Math.pow(i / bars, 1.55) * 280)
      );
      const val = this.freqData[binIdx] / 255;
      if (val >= this.peakCaps[i]) {
        this.peakCaps[i] = val;
        this.peakHold[i] = 16;
      } else if (this.peakHold[i] > 0) {
        this.peakHold[i] -= 1;
      } else {
        this.peakCaps[i] = Math.max(0, this.peakCaps[i] - 0.015);
      }

      const barH = Math.max(4, val * maxBarH);
      const x = padX + i * (barW + gap);
      const y = horizonY - barH;
      const hue = (195 + (i / bars) * 185 + t * 18) % 360;

      // Main LED segmented gradient bar
      const grad = ctx.createLinearGradient(0, horizonY, 0, horizonY - maxBarH);
      grad.addColorStop(0, `hsl(${hue}, 95%, 52%)`);
      grad.addColorStop(0.55, `hsl(${(hue + 40) % 360}, 100%, 60%)`);
      grad.addColorStop(1, `hsl(${(hue + 85) % 360}, 100%, 74%)`);
      ctx.fillStyle = grad;
      ctx.fillRect(x, y, barW, barH);

      // Horizontal LED slice grooves
      ctx.fillStyle = "rgba(7, 8, 14, 0.42)";
      for (let sy = horizonY - 6; sy > y; sy -= 7) {
        ctx.fillRect(x, sy, barW, 2);
      }

      // Falling crisp white peak cap
      const capY = horizonY - Math.max(6, this.peakCaps[i] * maxBarH) - 4;
      ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
      ctx.fillRect(x, capY, barW, 3);

      // Glossy floor reflection
      const reflH = Math.min(h - horizonY - 8, barH * 0.42);
      const reflGrad = ctx.createLinearGradient(0, horizonY + 3, 0, horizonY + 3 + reflH);
      reflGrad.addColorStop(0, `hsla(${hue}, 95%, 58%, 0.34)`);
      reflGrad.addColorStop(1, "rgba(7, 8, 14, 0)");
      ctx.fillStyle = reflGrad;
      ctx.fillRect(x, horizonY + 3, barW, reflH);
    }

    // Horizon divider sheen
    ctx.fillStyle = "rgba(255,255,255,0.16)";
    ctx.fillRect(padX, horizonY + 1, usableW, 1);
  }

  drawAmbience(ctx, t, energy) {
    const { width: w, height: h } = this;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const minDim = Math.min(w, h);

    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "rgba(5, 6, 12, 0.14)";
    ctx.fillRect(0, 0, w, h);

    ctx.save();
    ctx.translate(cx, cy);
    ctx.globalCompositeOperation = "lighter";

    // Drifting neon starfield particles
    for (const p of this.particles) {
      p.radius += p.speed * (1 + energy.bass * 3.8);
      if (p.radius > 0.95) p.radius = 0.05;
      const dist = p.radius * Math.max(w, h) * 0.65;
      const px = Math.cos(p.angle + this.phase * 0.25) * dist;
      const py = Math.sin(p.angle + this.phase * 0.25) * dist;
      const hue = (p.hueOffset + t * 42) % 360;
      ctx.fillStyle = `hsla(${hue}, 100%, 72%, ${Math.min(1, p.radius * 1.4) * 0.72})`;
      ctx.beginPath();
      ctx.arc(px, py, p.size * (0.6 + p.radius * 1.4), 0, Math.PI * 2);
      ctx.fill();
    }

    // Kaleidoscopic mirrored waveform rings (MilkDrop mood)
    const mirrors = 6;
    const ringCount = 3;
    for (let ring = 0; ring < ringCount; ring++) {
      const rBase = minDim * (0.14 + ring * 0.12 + energy.bass * 0.06);
      const hue = (t * 48 + ring * 95) % 360;
      for (let m = 0; m < mirrors; m++) {
        ctx.save();
        ctx.rotate((m / mirrors) * Math.PI * 2 + this.phase * (ring % 2 === 0 ? 0.55 : -0.4));
        ctx.beginPath();
        const segs = 48;
        for (let i = 0; i <= segs; i++) {
          const frac = i / segs;
          const wave = (this.waveData[Math.floor(frac * 220)] - 128) / 128;
          const angle = frac * (Math.PI / mirrors) * 2.2;
          const rad = rBase + wave * (46 + energy.mid * 52);
          const x = Math.cos(angle) * rad;
          const y = Math.sin(angle) * rad;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `hsla(${hue}, 100%, 64%, ${0.42 + energy.high * 0.35})`;
        ctx.lineWidth = 2.0 + energy.bass * 1.8;
        ctx.stroke();
        ctx.restore();
      }
    }

    ctx.restore();
  }

  async toggleFullscreen(containerEl) {
    const target = containerEl || this.canvas;
    if (!target) return false;
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
        return false;
      }
      if (target.requestFullscreen) {
        await target.requestFullscreen();
        setTimeout(() => this.resize(), 80);
        return true;
      }
    } catch {
      // Ignore if fullscreen denied
    }
    return false;
  }

  destroy() {
    this.stop();
    this.resizeObserver?.disconnect();
    if (this.audioCtx) {
      this.audioCtx.close().catch(() => {});
      this.audioCtx = null;
    }
  }
}
