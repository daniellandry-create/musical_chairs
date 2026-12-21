const lanes = ["Guitar A", "Guitar B", "Guitar C", "Guitar D", "Left pad", "Right pad"];
const colors = ["#ff6672", "#ff9c4a", "#cb87ff", "#5aaaff", "#ffd059", "#49dccc"];
const accent = "#c1f776";
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

function clock(seconds, precise = true) {
  const ms = Math.max(0, Math.round(seconds * 1000));
  const minutes = Math.floor(ms / 60000);
  const whole = String(Math.floor(ms / 1000) % 60).padStart(2, "0");
  return `${minutes}:${whole}` + (precise ? "." + String(ms % 1000).padStart(3, "0") : "");
}

function fitCanvas(canvas) {
  const ratio = window.devicePixelRatio || 1;
  const {width, height} = canvas.getBoundingClientRect();
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  return {ctx, width, height};
}

// Keep one amplitude per millisecond instead of retaining decoded audio in memory.
class Waveform {
  constructor(buffer) {
    const samples = buffer.getChannelData(0);
    const scale = buffer.sampleRate / 1000;
    this.peaks = new Float32Array(Math.ceil(buffer.duration * 1000));
    for (let i = 0; i < samples.length; i++) {
      const bin = Math.floor(i / scale);
      this.peaks[bin] = Math.max(this.peaks[bin], Math.abs(samples[i]));
    }
  }

  overview(width, duration) {
    // RMS keeps dynamics visible even in heavily limited recordings.
    const size = Math.ceil(width / 3);
    if (this.bars?.length === size && this.duration === duration) return this.bars;
    this.bars = new Float32Array(size);
    this.duration = duration;
    const interval = duration * 1000 * 3 / width;
    for (let i = 0; i < size; i++) {
      const start = Math.floor(i * interval);
      const end = Math.min(this.peaks.length, Math.floor((i + 1) * interval));
      let power = 0;
      for (let j = start; j < end; j++) power += this.peaks[j] ** 2;
      this.bars[i] = Math.min(1, 1.6 * Math.sqrt(power / Math.max(1, end - start)));
    }
    return this.bars;
  }
}

class Timeline {
  constructor(canvas, overview) {
    this.canvas = canvas;
    this.overview = overview;
    this.position = 0;
    this.duration = 30;
    this.bpm = 120;
    this.offsetMs = 0;
    this.divisions = 4;
    this.scale = 100;  // pixels per second
    this.left = 0;
    this.padding = 13;
    this.resize();
  }

  resize() {
    Object.assign(this, fitCanvas(this.canvas));
    this.mini = fitCanvas(this.overview);
    this.ruler = document.querySelector(".audio-row").getBoundingClientRect().height;
    this.rowHeight = (this.height - this.ruler) / lanes.length;
    this.panTo(this.left);
  }

  get span() { return (this.width - 2 * this.padding) / this.scale; }
  get beat() { return 60 / this.bpm; }
  x(t) { return (t - this.left) * this.scale + this.padding; }
  seconds(x) { return clamp(this.left + (x - this.padding) / this.scale, 0, this.duration); }
  row(y) { return clamp(Math.floor((y - this.ruler) / this.rowHeight), 0, 5); }
  y(row) { return this.ruler + this.rowHeight * (row + 0.5); }

  timestamp(seconds, free = false) {
    const ns = snappedTime(seconds, this.bpm, this.offsetMs, free ? 0 : this.divisions);
    return Math.min(ns, Math.round(this.duration * NS));
  }

  panTo(t) { this.left = clamp(t, 0, this.duration - this.span); }

  follow() {
    this.panTo(this.position - this.span * 0.32);
  }

  zoom(value, anchor) {
    if (anchor === undefined) {
      anchor = this.x(this.position);
      if (anchor < 0 || anchor > this.width) anchor = this.width / 2;
    }
    const time = this.seconds(anchor);
    this.scale = 18 * 40 ** (value / 100);
    this.panTo(time - (anchor - this.padding) / this.scale);
  }

  hitTest(events, x, y) {
    if (y < this.ruler) return null;
    const row = this.row(y);
    // Leave the adjacent grid slot clickable even for closely spaced triplets.
    const radius = this.divisions ? Math.min(11, this.beat * this.scale / this.divisions / 2) : 11;
    let best = null, distance = Infinity;
    for (const note of events) {
      if (note.row !== row) continue;
      const dx = x - this.x(note.timestamp / NS);
      if (Math.abs(dx) <= radius && Math.abs(dx) < distance && Math.abs(y - this.y(row)) < 19) {
        best = note;
        distance = Math.abs(dx);
      } else if (!best && dx > 0 && dx < note.duration / NS * this.scale && Math.abs(y - this.y(row)) < 10) {
        best = note;
      }
    }
    return best;
  }

  paintOverview() {
    const {ctx, width, height} = this.mini;
    const head = this.position / this.duration * width;
    const h = height - 21;
    ctx.clearRect(0, 0, width, height);
    const bars = this.wave?.overview(width, this.duration);
    for (let i = 0; i < width / 3; i++) {
      const amp = Math.max(1, (bars?.[i] || 0) * (h / 2 - 4));
      ctx.fillStyle = i * 3 < head ? "#b3db83" : "#707782";
      ctx.fillRect(i * 3, h / 2 - amp, 2, amp * 2);
    }
    const start = this.left / this.duration * width;
    const length = Math.min(width, this.span / this.duration * width);
    ctx.fillStyle = "#c1f77617";
    ctx.fillRect(start, 0, length, h);
    ctx.strokeStyle = "#beed7eb3";
    ctx.strokeRect(start + 0.5, 0.5, Math.max(1, length - 1), h - 1);
    ctx.fillStyle = accent;
    ctx.fillRect(clamp(head - 1, 0, width - 2), 0, 2, h);
    ctx.fillStyle = "#a4aab5";
    ctx.font = "12px ui-monospace, monospace";
    const interval = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find(t => t * width / this.duration >= 69) || this.duration;
    for (let t = 0; t < this.duration; t += interval) {
      const x = t / this.duration * width;
      if (x > width - 78) break;
      ctx.fillText(clock(t, false), x, height - 2);
    }
    ctx.textAlign = "right";
    ctx.fillText(clock(this.duration, false), width, height - 2);
    ctx.textAlign = "left";
  }

  paintGrid() {
    const {ctx, width, height, ruler, rowHeight, wave} = this;
    ctx.fillStyle = "#14151a";
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = "#1b1d23";
    ctx.fillRect(0, 0, width, ruler);
    for (let i = 0; i < 6; i++) {
      ctx.fillStyle = colors[i] + "07";
      ctx.fillRect(0, ruler + i * rowHeight, width, rowHeight);
    }
    const origin = this.offsetMs / 1000;
    const subdivisions = this.divisions || 1;
    const step = this.beat / subdivisions;
    const first = Math.floor((this.left - this.padding / this.scale - origin) / step);
    const last = Math.ceil((this.left + this.span + this.padding / this.scale - origin) / step);
    let labelEvery = 1;
    while (this.beat * this.scale * labelEvery < 86) labelEvery *= 2;
    ctx.font = "12px ui-monospace, monospace";
    for (let tick = first; tick <= last; tick++) {
      const t = origin + tick * step;
      if (t < 0) continue;
      const x = Math.round(this.x(t));
      const beat = tick % subdivisions === 0;
      const bar = tick % (subdivisions * 4) === 0;
      if (!beat && step * this.scale < 5) continue;
      ctx.fillStyle = bar ? "#464954" : beat ? "#343740" : "#ffffff0b";
      ctx.fillRect(x, ruler, 1, height - ruler);
      if (beat) {
        ctx.fillStyle = bar ? "#a3a8b3" : "#555966";
        ctx.fillRect(x, 20, 1, bar ? 10 : 5);
      }
      if (tick % (subdivisions * labelEvery) === 0) {
        ctx.fillStyle = bar ? "#e5e7ec" : "#a3a8b3";
        ctx.fillText(clock(t), x + 3, 16);
      }
    }
    for (let i = 0; i < 6; i++) {
      ctx.fillStyle = i === 4 || i === 0 ? "#464952" : "#30323a";
      ctx.fillRect(0, Math.round(ruler + i * rowHeight) - 1, width, i === 4 ? 2 : 1);
    }
    const center = (ruler + 27) / 2;
    ctx.fillStyle = "#707784";
    ctx.fillRect(0, center, width, 1);
    if (wave) {
      for (let x = 0; x < width; x++) {
        const first = Math.floor(1000 * (this.left + (x - this.padding) / this.scale));
        const end = Math.min(wave.peaks.length, first + Math.ceil(1000 / this.scale));
        let amp = 0;
        for (let i = Math.max(0, first); i < end; i++) amp = Math.max(amp, wave.peaks[i]);
        const half = amp * (ruler - 35) / 2;
        ctx.fillRect(x, center - half, 1, 2 * half);
      }
    }
    const end = this.x(this.duration);
    if (end < width) {
      ctx.fillStyle = "#08090c88";
      ctx.fillRect(end, 0, width - end, height);
    }
  }

  paintNote(note, selected = false, ghost = false) {
    const {ctx} = this;
    const {row, timestamp, duration} = note;
    const x = this.x(timestamp / NS);
    const length = duration / NS * this.scale;
    if (x < -length - 15 || x > this.width + 15) return;
    const y = this.y(row);
    const h = Math.min(27, this.rowHeight * 0.58);
    const w = Math.min(16, Math.max(9, this.beat * this.scale / 3));
    const color = colors[row];
    ctx.save();
    ctx.globalAlpha = ghost ? 0.48 : 1;
    if (length) {
      ctx.fillStyle = color + "69";
      ctx.fillRect(x, y - h / 4, length, h / 2);
      ctx.fillStyle = color;
      ctx.fillRect(x + length - 2, y - h / 4, 2, h / 2);
    }
    ctx.translate(x, y);
    const drum = row >= 4;
    if (drum) ctx.rotate(Math.PI / 4);
    const width = drum ? Math.min(18, h * 0.75) : w;
    const height = drum ? width : h;
    if (selected) {
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.roundRect(-width / 2 - 3, -height / 2 - 3, width + 6, height + 6, 6);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.roundRect(-width / 2, -height / 2, width, height, 4);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.fillStyle = "#1919244d";
    ctx.fillRect(-1, -height * 0.25, 2, height / 2);
    ctx.restore();
  }

  paint(events, selected, preview) {
    this.paintOverview();
    this.paintGrid();
    for (const event of events) {
      if (event !== selected && event !== preview?.before) this.paintNote(event);
    }
    if (selected && preview?.before !== selected && preview?.after !== selected) this.paintNote(selected, true);
    if (preview?.after) this.paintNote(preview.after, !!preview.before, !preview.before);
    const x = this.x(this.position);
    if (x < 0 || x > this.width) return;
    this.ctx.fillStyle = accent;
    this.ctx.fillRect(Math.round(x) - 1, 0, 2, this.height);
    this.ctx.beginPath();
    this.ctx.moveTo(x - 7, 0);
    this.ctx.lineTo(x + 7, 0);
    this.ctx.lineTo(x + 7, 9);
    this.ctx.lineTo(x, 16);
    this.ctx.lineTo(x - 7, 9);
    this.ctx.fill();
  }
}
