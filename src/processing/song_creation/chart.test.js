// Run with node --test chart.test.js. The editor itself has no Node dependency.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {Chart, snappedTime, nextTitle, copyFilename} = require("./chart.js");
const library = path.resolve(__dirname, "../../shared/song_jsons");
const read = name => JSON.parse(fs.readFileSync(path.join(library, name), "utf8"));

test("opening and exporting existing songs preserves both parts and metadata", () => {
  for (const name of fs.readdirSync(library).filter(file => file.endsWith(".json"))) {
    const song = read(name);
    assert.deepEqual(new Chart(song).export(), song, name);
  }
});

test("moving, adding and deleting preserve holds, sort by time and number each part separately", () => {
  const song = {
    name: "Example", audio_file: "backing.mp3", custom: 1,
    notes: [{timestamp: 4e9, lane: 0, duration: 5e8, id: 0, articulation: "slide"}],
  };
  const chart = new Chart(song);
  const original = chart.events[0];
  const moved = {...original, row: 3, timestamp: 3e9};
  const tap = {row: 1, timestamp: 2e9, duration: 0};
  const left = {row: 4, timestamp: 1e9, duration: 0};
  assert.ok(chart.edit(original, moved));
  assert.ok(chart.edit(null, tap));
  assert.ok(chart.edit(null, left));
  assert.equal(chart.edit(null, {...left}), false);
  assert.deepEqual(chart.export(), {
    ...song, notes: [
      {timestamp: 2e9, lane: 1, duration: 0, id: 0},
      {timestamp: 3e9, lane: 3, duration: 5e8, id: 1, articulation: "slide"},
    ],
    drum_notes: [{timestamp: 1e9, lane: 0, duration: 0, id: 0}],
  });
  chart.edit(tap, {...tap, row: 5});
  assert.deepEqual(chart.export().drum_notes[1], {timestamp: 2e9, lane: 1, duration: 0, id: 1});
  chart.edit(moved, null);
  assert.equal(chart.export().notes.length, 0);
  chart.undo();
  assert.equal(chart.export().notes.length, 1);
  chart.redo();
  assert.equal(chart.export().notes.length, 0);
  while (chart.past.length) chart.undo();
  assert.equal(chart.dirty, false);
  assert.deepEqual(chart.export(), song);
  chart.edit(null, left);
  assert.equal(chart.future.length, 0);
});

test("quarter, eighth, triplet and free time, with grid phase and no negative time", () => {
  assert.equal(snappedTime(0.37, 120, 50, 1), 550000000);
  assert.equal(snappedTime(0.37, 120, 50, 2), 300000000);
  assert.equal(snappedTime(0.37, 120, 50, 3), 383333333);
  assert.equal(snappedTime(0.375123456, 120, 50, 0), 375123456);
  assert.equal(snappedTime(0.01, 120, 330, 1), 0);
});

test("three eighth or six sixteenth triplet steps fill a beat with no cumulative drift", () => {
  for (const divisions of [3, 6]) {
    const beat = 60 / 103.06;
    for (let i = 0; i <= divisions; i++) {
      const target = 0.26 + (400 + i / divisions) * beat;
      assert.equal(snappedTime(target + 0.025, 103.06, 260, divisions), Math.round(target * 1e9));
    }
  }
});

test("a named copy includes edits to both parts without renaming or changing its source", () => {
  const source = read("life_is_a_highway.json");
  const chart = new Chart(source);
  chart.edit(chart.events[0], {...chart.events[0], row: 1});
  chart.edit(null, {row: 5, timestamp: 1e9, duration: 0});
  const title = nextTitle(source.name);
  const copy = chart.export(title);
  assert.equal(copy.name, "Life Is a Highway (Copy)");
  assert.equal(copyFilename(title), "life_is_a_highway_copy.json");
  assert.equal(copyFilename(nextTitle("Test song V4")), "test_song_v5.json");
  assert.equal(copyFilename("../Test / Song"), "test_song.json");
  assert.equal(copyFilename("  "), "");
  assert.equal(copy.notes[0].lane, 1);
  assert.equal(copy.drum_notes[0].lane, 1);
  assert.equal(copy.drum_notes.length, source.drum_notes.length + 1);
  assert.equal(copy.audio_file, source.audio_file);
  assert.deepEqual(source, read("life_is_a_highway.json"));
  assert.deepEqual(new Chart(copy).export(), copy);
});

test("Life Is a Highway guitar heads and releases stay on the measured grid with time to change lanes", () => {
  const chart = new Chart(read("life_is_a_highway.json"));
  const guitar = chart.events.filter(note => note.row < 4);
  assert.ok(guitar.length > 0);
  assert.equal(guitar.length, chart.song.notes.length);
  let previousEnd = 0;
  for (const note of guitar) {
    assert.ok(note.timestamp - previousEnd >= 250000000);
    previousEnd = note.timestamp + note.duration;
    for (const time of [note.timestamp, previousEnd]) {
      assert.equal(snappedTime(time / 1e9, 103.06, 260, 6), time);
    }
  }
});

test("bad lanes and non-integer nanosecond times produce an import error", () => {
  const note = {timestamp: 1, lane: 2, duration: 0, id: 0};
  assert.throws(() => new Chart({name: "Bad", notes: [], drum_notes: [note]}), /drum note/);
  assert.throws(() => new Chart({name: "Bad", notes: [{...note, timestamp: 0.35}]}), /guitar note/);
});
