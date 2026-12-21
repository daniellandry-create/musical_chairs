# Chart Studio

On a Mac, double-click `start.command` in Finder. It starts a local server, opens the browser, and loads Life is a Highway V4 and its MP3. Keep the Terminal window open while working. Press Control+C there to stop the server.

From the repository root, you can also run the following with Python 3.9 or newer.

```sh
python3 src/processing/song_creation/serve.py --open
```

Click the song title to switch between files in `src/shared/song_jsons`. The editor looks up each chart’s `audio_file` in `src/processing/mp3s`. You can also open `index.html` directly in a browser, then use **Open JSON** and **Add audio** to choose the files manually. The editor can run silently if you have no audio.

## Editing

- **Scrub** by dragging the full-song waveform or the detailed waveform over the lanes. Space plays or pauses. Stop rewinds. The highlighted region on the upper waveform shows the visible time range.
- **Navigate** by scrolling over the lanes or using the zoom controls. Scrolling during playback turns off **Follow**. Turn it back on to return to the playhead.
- **Set the grid** with BPM, offset in milliseconds and **Snap**. Under **Triplets**, choose **1/8 T** for three equal steps per quarter-note beat or **1/16 T** for six. To place an eighth-note triplet, click on a beat and the two grid lines immediately after it. Zoom in with + if the lines are crowded. Switch back to a straight grid at any time. Existing notes stay in place. Hold Option or Alt for a free edit.
- **Draw** by clicking a lane, drag a note to change its lane or time, or Shift-drag to draw a hold. Select a note to adjust its hold length in milliseconds. Right-click, use **Erase**, or press Delete to remove it.
- **Tap in time** with A/S/D/F for guitar and J/K for drums. Each key press adds one note at the playhead with the current snap setting. Keyboard auto-repeat is ignored. The keyboard button lists more shortcuts.
- **Save as…** (⌘/Ctrl + Shift + S) creates a separate song from the current chart, including both parts and all edits. Enter a new title, check the generated filename, and choose **Save to library**. For example, Life is a Highway V5 creates `life_is_a_highway_v5.json` in `src/shared/song_jsons`. The editor switches to the new version. Existing files cannot be overwritten. Click the song title to reopen either version. Restart an already running game to refresh its song list.
- **Download copy** in the same dialog saves a named JSON through your browser. This option also works when you open the HTML directly. **Export JSON** (⌘/Ctrl + S) keeps the current song title and downloads an `_edited.json` file. Neither download writes to the library automatically.

All saves keep the chart’s original audio reference, even if you picked a different preview track. They sort each part, assign IDs from zero per player, and keep timestamps and durations in nanoseconds. Subsequent edits live in the tab until you save another version or export.

Empty drum lanes stay empty on export. The game can still generate its fallback drums when it loads the song. The chair can face only one guitar lane at a time, so leave room to release a hold before the next note.

## Life is a Highway V4

The local MP3 lines up at 103.06 BPM in 4/4 with a 260 ms grid offset. The [guitar score](https://www.infinitesound.com.au/wp-content/uploads/2024/11/Life-is-a-Highway-Tom-Cochrane-Full-Score.pdf), [Drumeo transcription](https://d1923uyy6spedc.cloudfront.net/content-image-1606163197.pdf) and [Rascal Flatts lyrics](https://www.rascalflatts.com/lyrics/all/greatest-hits-volume-1) helped identify the sections. The four-lane arrangement follows the V3 performance.

| First occurrence | Guitar pattern |
| --- | --- |
| 0:02.880 | Repeated lane D accents, also heard in the quieter final chorus |
| 0:12.195 | Four-bar riff with a pickup, DCBB / CBAA / BACC / BBCC |
| 0:30.534 | Quarter notes, one bar each on B / A / C / C |
| 0:49.164 | Descending sustained chords, D / C / B / A |
| 0:58.770 | The riff returns under the chorus |
| 2:22.313 | Bridge holds, A / B / D / C twice |

V3 recorded key-down events only. A roughly half-second delay followed by repeats every 83 ms indicated many held keys. Hold lengths and some lane choices are inferred. The editor uses the measured grid for all charts referencing this MP3. Other songs start at 120 BPM with zero offset.

The arrangement in `chart/life_is_a_highway.py` reads V3 for metadata and prints V4 to standard output. From this folder, run `node --test chart.test.js` to check timing, editing, and JSON round trips. Node is only needed for the tests.
