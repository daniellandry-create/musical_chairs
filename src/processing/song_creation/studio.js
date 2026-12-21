"use strict";
const $ = id => document.getElementById(id);
const icons = {
  copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h1"/>',
  play: '<path fill="currentColor" stroke="none" d="M6 4a1.4 1.4 0 0 1 2.1-1.2l13 8a1.4 1.4 0 0 1 0 2.4l-13 8A1.4 1.4 0 0 1 6 20Z"/>',
  pause: '<path stroke-width="4" d="M8 5v14m8-14v14"/>',
  start: '<path fill="currentColor" d="M19 5 8 12l11 7Z"/><path stroke-width="2.5" d="M5 5v14"/>',
  stop: '<rect fill="currentColor" x="5" y="5" width="14" height="14" rx="2"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  keyboard: '<rect x="1.5" y="5" width="21" height="14" rx="3"/><path d="M5 9h.2m3.2 0h.2m3.2 0h.2m3.2 0h.2m3.2 0h.2M5 12h.2m3.2 0h.2m3.2 0h.2m3.2 0h.2m3.2 0h.2M8 15.5h8"/>',
  folder: '<path d="M3 18.5V6a2 2 0 0 1 2-2h5l2.5 3H19a2 2 0 0 1 2 2v1M3 19l2-8h17l-2 8a1.5 1.5 0 0 1-1.5 1H4.5A1.5 1.5 0 0 1 3 19Z"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4"/>',
  pen: '<path d="M4 16 16.5 3.5a2.83 2.83 0 0 1 4 4L8 20l-5 1Zm10-10 4 4"/>',
  eraser: '<path d="m4 17 11-13a2 2 0 0 1 3 0l3 3a2 2 0 0 1 0 3L12 21H8Zm5-6 7 6m-5 4h10"/>',
  undo: '<path d="m9 5-6 6 6 6M3 11h11q7 0 7 8"/>',
  redo: '<path d="m15 5 6 6-6 6m6-6H10q-7 0-7 8"/>',
  magnet: '<path d="M3 4h5v9a4 4 0 0 0 8 0V4h5v9a9 9 0 0 1-18 0ZM3 8h5m8 0h5"/>',
  follow: '<path d="M3 9V5h4m10 0h4v4M3 15v4h4m10 0h4v-4M12 2v20m-3-9 3-3 3 3"/>',
  minus: '<path d="M5 12h14"/>', plus: '<path d="M5 12h14M12 5v14"/>',
  wave: '<path d="M2 10v4m4-8v12m4-15v18m4-13v8m4-10v12m4-8v4"/>',
  mouse: '<rect x="5" y="2" width="14" height="20" rx="7"/><path d="M12 6v4"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
  guitar: '<path d="M12 9 19 2l3 3-7 7q1 4-2.5 4.5C12 22 6 23 3 19s0-8 4-8q1-3.5 5-2Z"/><circle cx="10" cy="14" r="1.5"/>',
  drums: '<ellipse cx="12" cy="11" rx="10" ry="4"/><path d="M2 11v6a10 4 0 0 0 20 0v-6M7 15v5m10-5v5M10 11 5 2m9 9 6-9"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
};
function icon(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
}
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));
const keys = "asdfjk";
$("labels").innerHTML = lanes.map((name, i) =>
  `<div class="lane" style="--lane:${colors[i]}"><span class="swatch"></span>${name}<kbd>${keys[i].toUpperCase()}</kbd></div>`).join("");

const view = new Timeline($("timeline"), $("overview"));
const player = new Audio();
const served = location.protocol !== "file:";
let chart, filename, selected, drag, hover;
let playing = false, follow = true, erase = false, speed = 1;
let frame, anchorTime, anchorPosition, toastTimer, loadId = 0;
const defaultHint = $("tip").textContent;

function message(text) {
  clearTimeout(toastTimer);
  $("message").textContent = text;
  $("message").hidden = false;
  toastTimer = setTimeout(() => $("message").hidden = true, 3400);
}

function paint() {
  view.paint(chart?.events || [], selected, drag?.type === "note" ? drag : hover);
  $("current").textContent = clock(view.position);
  $("overview").setAttribute("aria-valuenow", view.position.toFixed(2));
  $("overview").setAttribute("aria-valuetext", clock(view.position));
}

function select(note) {
  selected = note;
  $("inspector").hidden = !note;
  $("hint").hidden = !!note;
  if (note) {
    $("selectedLabel").textContent = lanes[note.row];
    $("selectedLabel").style.color = colors[note.row];
    $("selectedTime").textContent = clock(note.timestamp / NS);
    $("duration").value = +(note.duration / 1e6).toFixed(3);
  }
}

function refresh() {
  const events = chart?.events || [];
  const guitar = events.filter(note => note.row < 4).length;
  $("guitarCount").textContent = guitar;
  $("drumCount").textContent = events.length - guitar;
  $("undo").disabled = !chart?.past.length;
  $("redo").disabled = !chart?.future.length;
  $("dirty").hidden = !chart?.dirty;
  $("empty").hidden = !!chart;
  $("saveAs").disabled = $("export").disabled = $("stop").disabled = $("start").disabled = !chart;
  $("audio").disabled = !chart;
  const last = events.reduce((end, n) => Math.max(end, (n.timestamp + n.duration) / NS), 0);
  view.duration = player.src && Number.isFinite(player.duration)
    ? Math.max(player.duration, last) : Math.max(30, last + 3);
  view.position = Math.min(view.position, view.duration);
  view.panTo(view.left);
  $("total").textContent = " / " + clock(view.duration, false);
  $("overview").setAttribute("aria-valuemax", view.duration);
  hover = null;
  paint();
}

function commit(before, after) {
  if (!chart.edit(before, after)) {
    if (!before || (after && (before.timestamp !== after.timestamp || before.row !== after.row))) {
      message("There’s already a note here.");
    }
    select(before);
  } else {
    select(after);
  }
  refresh();
}

function historyStep(direction) {
  if (!chart) return;
  chart[direction]();
  select(null);
  refresh();
}

function tool(erasing) {
  erase = erasing;
  hover = null;
  $("draw").setAttribute("aria-pressed", !erase);
  $("erase").setAttribute("aria-pressed", erase);
  $("tip").textContent = erase ? "Click a note to delete it" : defaultHint;
  select(null);
  paint();
}

// Use the media clock while audio is available. A monotonic clock lets silent
// charts and notes extending beyond the audio be previewed the same way.
function positionNow() {
  if (!playing) return view.position;
  if (player.src && !player.ended && !player.paused) return player.currentTime;
  return Math.min(view.duration, anchorPosition + (performance.now() - anchorTime) / 1000 * speed);
}

function setPlayButton() {
  $("play").innerHTML = icon(playing ? "pause" : "play");
  $("play").title = playing ? "Pause (Space)" : "Play (Space)";
  $("play").setAttribute("aria-label", playing ? "Pause" : "Play");
}

function tick() {
  view.position = positionNow();
  if (follow && !drag) view.follow();
  paint();
  if (view.position >= view.duration) pause();
  else frame = requestAnimationFrame(tick);
}

function pause() {
  view.position = positionNow();
  playing = false;
  player.pause();
  cancelAnimationFrame(frame);
  setPlayButton();
  paint();
}

function play() {
  if (playing || $("play").disabled) return;
  if (view.position >= view.duration) view.position = 0;
  anchorPosition = view.position;
  anchorTime = performance.now();
  playing = true;
  if (player.src && view.position < player.duration) {
    player.currentTime = view.position;
    player.playbackRate = speed;
    player.play().catch(error => {
      if (error.name !== "AbortError") {
        pause();
        message("Playback failed. Choose an audio file in the Audio row.");
      }
    });
  }
  setPlayButton();
  tick();
}

player.onended = () => {
  if (!playing) return;
  anchorPosition = player.duration;
  anchorTime = performance.now();
  if (player.duration >= view.duration) pause();
};

function seek(seconds, center = true) {
  const resume = playing;
  if (resume) pause();
  view.position = clamp(seconds, 0, view.duration);
  if (center) view.follow();
  hover = null;
  if (resume && view.position < view.duration) play();
  else paint();
}

$("play").onclick = () => playing ? pause() : play();
$("start").onclick = () => seek(0);
$("stop").onclick = () => { pause(); seek(0); };
$("speed").onchange = () => {
  const resume = playing;
  pause();
  speed = +$("speed").value;
  if (resume) play();
  $("speed").blur();
};

function clearAudio() {
  if (player.src) {
    URL.revokeObjectURL(player.src);
    player.removeAttribute("src");
    player.load();
  }
  view.wave = null;
}

function chooseAudioLabel(text, title, missing = false) {
  $("audio").querySelector("span").textContent = text;
  $("audio").title = title;
  $("audio").classList.toggle("missing", missing);
}

async function attachAudio(blobPromise, name) {
  const id = ++loadId;
  pause();
  clearAudio();
  $("play").disabled = true;
  chooseAudioLabel("Loading…", name || "Choose audio");
  refresh();
  try {
    const blob = await blobPromise;
    if (id !== loadId) return;
    if (!blob) throw new Error("No audio");
    player.src = URL.createObjectURL(blob);
    await new Promise((resolve, reject) => {
      player.onloadedmetadata = resolve;
      player.onerror = reject;
      player.onabort = () => { if (id !== loadId) reject(); };
    });
    if (id !== loadId) return;
    chooseAudioLabel("Audio", name + " · Click to replace preview");
    $("play").disabled = false;
    refresh();
    try {
      const decoder = new OfflineAudioContext(1, 1, 16000);
      const buffer = await decoder.decodeAudioData(await blob.arrayBuffer());
      if (id !== loadId) return;
      view.wave = new Waveform(buffer);
      paint();
    } catch {
      if (id === loadId) message("Audio loaded, but the waveform could not be decoded.");
    }
  } catch {
    if (id !== loadId) return;
    clearAudio();
    chooseAudioLabel("Add audio", "Silent preview · Choose an audio file", true);
    $("play").disabled = false;
    refresh();
    if (name) message(`Choose ${name} in the Audio row to hear the song.`);
  }
}

async function fetchLocal(path) {
  const response = await fetch(path, {cache: "no-store"});
  if (!response.ok) throw new Error("Could not read " + path);
  return response;
}

function showTitle(name) {
  filename = name;
  $("songTitle").textContent = chart.song.name || name;
  $("library").title = name + " · Choose a chart";
  document.title = $("songTitle").textContent + " · Chart Studio";
}

function loadSong(data, name) {
  const next = new Chart(data);
  if (chart?.dirty && !confirm("Discard unsaved edits and open another chart?")) return;
  pause();
  chart = next;
  selected = drag = hover = null;
  showTitle(name);
  const highway = data.audio_file === "life_is_a_highway.mp3";
  view.bpm = $("bpm").value = highway ? 103.06 : 120;
  view.offsetMs = $("offset").value = highway ? 260 : 0;
  view.divisions = $("snap").value = highway ? 6 : 4;
  view.left = view.position = 0;
  setFollow(true);
  tool(false);
  const audio = data.audio_file;
  const blob = served && audio ? fetchLocal("audio/" + encodeURIComponent(audio)).then(r => r.blob()) : null;
  attachAudio(blob, audio);
}

async function openLibrarySong(name) {
  try {
    const response = await fetchLocal("charts/" + encodeURIComponent(name));
    loadSong(await response.json(), name);
  } catch (error) {
    message(error.message);
  }
}

async function library(initial = false) {
  if (!served) {
    if (!initial) $("jsonFile").click();
    return;
  }
  try {
    const names = await (await fetchLocal("charts")).json();
    if (initial && names.length) {
      const preferred = names.find(n => n === "life_is_a_highway_v4.json") ||
                        names.find(n => n === "life_is_a_highway_v3.json") || names[0];
      return openLibrarySong(preferred);
    }
    $("songList").replaceChildren();
    for (const name of names) {
      const entry = document.createElement("button");
      const label = document.createElement("span");
      label.textContent = name;
      entry.append(label);
      entry.classList.toggle("active", name === filename);
      entry.onclick = () => { $("songs").close(); openLibrarySong(name); };
      $("songList").append(entry);
    }
    if (!initial) $("songs").showModal();
  } catch {
    message("Library unavailable. Use Open JSON to select a file.");
  }
}

$("library").onclick = () => library();
$("browse").onclick = () => { $("songs").close(); $("jsonFile").click(); };
$("open").onclick = $("empty").querySelector("button").onclick = () => $("jsonFile").click();
$("audio").onclick = () => $("audioFile").click();
$("audioFile").onchange = event => {
  const file = event.target.files[0];
  if (file) attachAudio(file, file.name);
  event.target.value = "";
};
$("jsonFile").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try { loadSong(JSON.parse(await file.text()), file.name); }
  catch (error) { message("Could not open chart. " + error.message); }
};
function downloadSong(data, name) {
  const blob = new Blob([JSON.stringify(data, null, 4)], {type: "application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  chart.saved = chart.events;
  refresh();
  message("Exported " + link.download);
}
$("export").onclick = () => downloadSong(chart.export(), filename.replace(/\.json$/i, "") + "_edited.json");

const copyDialog = $("copyDialog");
const copyName = $("copyName");
const copyError = $("copyError");
function previewCopy() {
  $("copyFile").textContent = copyFilename(copyName.value) || "Enter a name containing letters or numbers.";
  copyError.hidden = true;
}
copyName.oninput = previewCopy;
$("saveAs").onclick = () => {
  pause();
  copyName.value = nextTitle(chart.song.name);
  $("downloadCopy").hidden = !served;
  $("createCopy").textContent = served ? "Save to library" : "Download copy";
  previewCopy();
  copyDialog.showModal();
  copyName.select();
};

async function saveCopy(toLibrary) {
  const title = copyName.value.trim();
  const name = copyFilename(title);
  const data = chart.export(title);
  const buttons = copyDialog.querySelectorAll("button");
  try {
    if (!name || title === chart.song.name.trim() || name === filename.toLowerCase()) {
      throw new Error("Choose a new song name and a different filename.");
    }
    if (toLibrary) {
      buttons.forEach(button => button.disabled = true);
      copyName.readOnly = true;
      const response = await fetch("charts/" + encodeURIComponent(name), {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
      });
      if (response.status === 409) throw new Error("That file already exists. Choose another name.");
      if (response.status !== 201) throw new Error("Could not save to the library. Try downloading a copy.");
      message("Saved " + name + " to the song library.");
    } else {
      downloadSong(data, name);
    }
    // Keep the same timeline, selection, audio and undo history in the new version.
    chart.song = data;
    chart.saved = chart.events;
    showTitle(name);
    refresh();
    copyDialog.close();
  } catch (error) {
    copyError.textContent = error instanceof TypeError
      ? "Library unavailable. Restart Chart Studio or download a copy." : error.message;
    copyError.hidden = false;
  } finally {
    buttons.forEach(button => button.disabled = false);
    copyName.readOnly = false;
  }
}
copyDialog.oncancel = event => { if (copyName.readOnly) event.preventDefault(); };
$("downloadCopy").onclick = () => saveCopy(false);
$("copyForm").onsubmit = event => {
  event.preventDefault();
  if (!copyName.readOnly) saveCopy(served);
};
window.addEventListener("beforeunload", event => {
  if (chart?.dirty) { event.preventDefault(); event.returnValue = true; }
});

function setFollow(enabled) {
  follow = enabled;
  $("follow").setAttribute("aria-pressed", follow);
  if (follow) view.follow();
  paint();
}

function zoom(value, anchor) {
  $("zoom").value = value;
  view.zoom(+$("zoom").value, anchor);
  hover = null;
  paint();
}

$("follow").onclick = () => setFollow(!follow);
$("draw").onclick = () => tool(false);
$("erase").onclick = () => tool(true);
$("undo").onclick = () => historyStep("undo");
$("redo").onclick = () => historyStep("redo");
$("remove").onclick = () => { if (selected) commit(selected, null); };
$("zoomIn").onclick = () => zoom(+$("zoom").value + 8);
$("zoomOut").onclick = () => zoom(+$("zoom").value - 8);
$("zoom").oninput = () => zoom(+$("zoom").value);
$("snap").onchange = () => {
  view.divisions = +$("snap").value;
  $("snap").blur();
  paint();
};
$("bpm").onchange = () => {
  if ($("bpm").valueAsNumber >= 1 && $("bpm").validity.valid) view.bpm = +$("bpm").value;
  $("bpm").value = view.bpm;
  paint();
};
$("offset").onchange = () => {
  const ms = $("offset").valueAsNumber;
  if (Number.isFinite(ms) && Math.abs(ms) <= 86400000) view.offsetMs = ms;
  $("offset").value = view.offsetMs;
  paint();
};
$("duration").onchange = () => {
  if (!selected) return;
  const duration = Math.round($("duration").valueAsNumber * 1e6);
  if (Number.isSafeInteger(duration) && duration >= 0) commit(selected, {...selected, duration});
  else select(selected);
};
$("help").onclick = () => $("shortcuts").showModal();
document.querySelectorAll(".close").forEach(button => button.onclick = () => button.closest("dialog").close());

function coords(event) {
  const rect = event.currentTarget.getBoundingClientRect();
  return {x: event.clientX - rect.left, y: event.clientY - rect.top};
}

function scrub(x) {
  if (drag.type === "overview") seek(x / view.mini.width * view.duration);
  else seek(view.seconds(x), false);
}

function pointerDown(event) {
  if (!chart || drag || !event.isPrimary || event.button === 1) return;
  const {x, y} = coords(event);
  const mini = event.currentTarget === view.overview;
  const before = mini ? null : view.hitTest(chart.events, x, y);
  event.currentTarget.focus({preventScroll: true});
  hover = null;
  if (event.button === 2 || (!mini && y >= view.ruler && erase)) {
    if (before) commit(before, null);
    return;
  }
  event.currentTarget.setPointerCapture(event.pointerId);
  if (mini || y < view.ruler) {
    drag = {type: mini ? "overview" : "ruler", resume: playing};
    pause();
    select(null);
    scrub(x);
    return;
  }
  if (view.x(view.duration) < x) return;
  if (playing) pause();
  const after = before || {row: view.row(y), timestamp: view.timestamp(view.seconds(x), event.altKey), duration: 0};
  select(before);
  drag = {type: "note", x, y, before, after, hold: event.shiftKey,
          origin: after.timestamp, grab: before ? x - view.x(before.timestamp / NS) : 0};
  paint();
}

function pointerMove(event) {
  if (!chart || !event.isPrimary) return;
  const {x, y} = coords(event);
  if (drag && drag.type !== "note") { scrub(x); return; }
  if (event.currentTarget !== view.canvas) return;
  if (drag) {
    if (Math.hypot(x - drag.x, y - drag.y) < 3 && !drag.moved) return;
    drag.moved = true;
    if (drag.hold) {
      const end = view.timestamp(view.seconds(x), event.altKey);
      drag.after = {...drag.after, duration: Math.max(0, end - drag.origin)};
    } else {
      const timestamp = view.timestamp(view.seconds(x - drag.grab), event.altKey);
      drag.after = {...drag.after, row: view.row(y), timestamp};
    }
    select(drag.after);
  } else {
    const hit = view.hitTest(chart.events, x, y);
    const ruler = y < view.ruler;
    view.canvas.style.cursor = ruler ? "ew-resize" : erase ? "pointer" : hit ? "grab" : "crosshair";
    hover = null;
    if (!ruler && !hit && !erase && !playing && view.x(view.duration) >= x) {
      hover = {after: {row: view.row(y), timestamp: view.timestamp(view.seconds(x), event.altKey), duration: 0}};
    }
  }
  paint();
}

function endDrag(cancel = false) {
  if (!drag) return;
  const action = drag;
  drag = null;
  if (action.type === "note") {
    if (cancel || (action.before && !action.moved)) {
      select(action.before);
      paint();
    } else {
      commit(action.before, action.after);
    }
  } else if (action.resume) play();
}

for (const canvas of [view.canvas, view.overview]) {
  canvas.onpointerdown = pointerDown;
  canvas.onpointermove = pointerMove;
  canvas.onpointerup = () => endDrag();
  canvas.onpointercancel = canvas.onlostpointercapture = () => endDrag(true);
  canvas.oncontextmenu = event => event.preventDefault();
}
view.canvas.onpointerleave = () => { hover = null; paint(); };
view.canvas.addEventListener("wheel", event => {
  event.preventDefault();
  if (drag || !chart) return;
  if (event.ctrlKey || event.metaKey) {
    zoom(+$("zoom").value - Math.sign(event.deltaY) * 3, coords(event).x);
  } else {
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
    view.panTo(view.left + delta * (event.deltaMode ? 24 : 1) / view.scale);
    if (playing) setFollow(false);
    hover = null;
    paint();
  }
}, {passive: false});

function arrows(key, free) {
  const horizontal = key === "ArrowRight" || key === "ArrowLeft";
  const dir = key === "ArrowRight" || key === "ArrowDown" ? 1 : -1;
  const step = !free && view.divisions ? view.beat / view.divisions : 0.01;
  if (!selected) {
    if (horizontal) seek(view.position + dir * step);
    return;
  }
  const note = {...selected};
  if (horizontal) note.timestamp = view.timestamp(note.timestamp / NS + dir * step, free);
  else note.row = clamp(note.row + dir, 0, 5);
  commit(selected, note);
  const t = note.timestamp / NS;
  if (view.x(t) < 10 || view.x(t) > view.width - 10) view.panTo(t - view.span / 2);
  paint();
}

document.addEventListener("keydown", event => {
  if (document.querySelector("dialog[open]")) return;
  if (event.target.matches("input[type=number], select")) {
    if (event.key === "Enter" || event.key === "Escape") event.target.blur();
    return;
  }
  const key = event.key.toLowerCase();
  if (key === "escape") {
    if (drag) endDrag(true);
    else { select(null); paint(); }
    return;
  }
  if (drag || !chart) return;
  if (event.metaKey || event.ctrlKey) {
    if (key === "z") historyStep(event.shiftKey ? "redo" : "undo");
    else if (key === "y") historyStep("redo");
    else if (key === "s") $(event.shiftKey ? "saveAs" : "export").click();
    else return;
  } else if (key === " ") {
    if (!event.repeat) $("play").click();
  } else if (key === "home") seek(0);
  else if (key === "1" || key === "2") tool(key === "2");
  else if (key === "-" || key === "=" || key === "+") zoom(+$("zoom").value + (key === "-" ? -8 : 8));
  else if (key === "delete" || key === "backspace") $("remove").click();
  else if (key.startsWith("arrow")) {
    if (event.target === $("zoom")) return;
    arrows(event.key, event.altKey);
  } else if (keys.includes(key) && !event.repeat) {
    commit(null, {row: keys.indexOf(key), timestamp: view.timestamp(positionNow(), event.altKey), duration: 0});
  } else return;
  event.preventDefault();
});

new ResizeObserver(() => { view.resize(); paint(); }).observe(view.canvas);
new ResizeObserver(() => { view.resize(); paint(); }).observe(view.overview);
$("play").disabled = true;
zoom(view.width < 550 ? 17 : +$("zoom").value);
refresh();
library(true);
