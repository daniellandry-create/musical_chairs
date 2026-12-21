// The game stores integer nanoseconds and restarts IDs at zero for each player.
const NS = 1_000_000_000;
const PARTS = ["notes", "drum_notes"];

function nextTitle(title) {
  const version = title.match(/^(.*\bv)(\d+)$/i);
  return version ? version[1] + (Number(version[2]) + 1) : title + " (Copy)";
}

function copyFilename(title) {
  const stem = title.normalize("NFKD").toLowerCase().replace(/\p{M}/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, "_").replace(/^_|_$/g, "");
  return stem ? stem + ".json" : "";
}

function snappedTime(seconds, bpm, offsetMs, divisions) {
  const step = 60 / bpm / divisions;
  const start = offsetMs / 1000;
  const time = divisions ? start + Math.round((seconds - start) / step) * step : seconds;
  return Math.max(0, Math.round(time * NS));
}

class Chart {
  constructor(song) {
    if (typeof song?.name !== "string" || !Array.isArray(song.notes)) {
      throw new Error("Expected a song with a name and a notes array.");
    }
    this.song = song;
    this.events = [];
    this.past = [];
    this.future = [];
    for (const part of PARTS) {
      const drum = part === "drum_notes";
      const notes = song[part] === undefined ? [] : song[part];
      if (!Array.isArray(notes)) throw new Error(`Expected an array for ${part}.`);
      notes.forEach((note, index) => {
        const {timestamp, lane, duration} = note || {};
        if (![timestamp, lane, duration].every(number => Number.isSafeInteger(number) && number >= 0)
            || lane >= (drum ? 2 : 4)) {
          throw new Error(`Invalid ${drum ? "drum" : "guitar"} note at index ${index}.`);
        }
        this.events.push({row: lane + (drum ? 4 : 0), timestamp, duration, original: note});
      });
    }
    this.saved = this.events;
  }

  get dirty() { return this.saved !== this.events; }

  // A drag is one transaction. Only the changed note needs a new object.
  edit(before, after) {
    if (before && !this.events.includes(before)) return false;
    if (after && this.events.some(note => note !== before &&
        note.row === after.row && note.timestamp === after.timestamp)) return false;
    if (before && after && before.row === after.row &&
        before.timestamp === after.timestamp && before.duration === after.duration) return false;
    this.past.push(this.events);
    if (this.past.length > 150) this.past.shift();
    this.future.length = 0;
    this.events = this.events.filter(note => note !== before);
    if (after) this.events.push(after);
    return true;
  }

  undo() {
    if (!this.past.length) return;
    this.future.push(this.events);
    this.events = this.past.pop();
  }

  redo() {
    if (!this.future.length) return;
    this.past.push(this.events);
    this.events = this.future.pop();
  }

  export(name = this.song.name) {
    const data = {...this.song, name};
    PARTS.forEach((part, index) => {
      const notes = this.events.filter(note => (note.row >= 4) === Boolean(index));
      if (!notes.length && !(part in data)) return;
      data[part] = notes.sort((a, b) => a.timestamp - b.timestamp)
        .map(({row, timestamp, duration, original}, id) =>
          ({...original, timestamp, lane: row - 4 * index, duration, id}));
    });
    return data;
  }
}

if (typeof module !== "undefined") module.exports = {Chart, snappedTime, nextTitle, copyFilename};
