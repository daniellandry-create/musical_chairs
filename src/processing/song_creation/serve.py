"""Run Chart Studio on localhost. Library writes can only create new songs."""

import argparse
import json
import mimetypes
import os
import re
import shutil
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
CHARTS = HERE.parents[1] / "shared" / "song_jsons"
AUDIO = HERE.parent / "mp3s"
ASSETS = {"index.html", "studio.css", "chart.js", "timeline.js", "studio.js"}
AUDIO_TYPES = {".mp3", ".ogg", ".m4a", ".wav", ".flac", ".aac"}


def save_copy(folder, filename, song):
    if not re.fullmatch(r"[\w-]+\.json", filename) or len(filename.encode()) > 255:
        raise ValueError("Invalid chart filename")
    if not isinstance(song, dict) or not isinstance(song.get("name"), str) or not song["name"].strip():
        raise ValueError("Missing song name")
    for field, lanes in (("notes", 4), ("drum_notes", 2)):
        notes = song.get(field, [] if field == "drum_notes" else None)
        if not isinstance(notes, list):
            raise ValueError("Invalid part")
        previous = 0
        for index, note in enumerate(notes):
            if not isinstance(note, dict) or any(
                type(note.get(key)) is not int or note[key] < 0
                for key in ("timestamp", "lane", "duration", "id")
            ):
                raise ValueError("Invalid note")
            if note["lane"] >= lanes or note["id"] != index or note["timestamp"] < previous:
                raise ValueError("Invalid lane, ID or note order")
            previous = note["timestamp"]

    # The game scans every *.json at startup. Publish a complete file atomically,
    # and let the filesystem reject an existing name even if two tabs race.
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8") as tmp:
        json.dump(song, tmp, indent=4, allow_nan=False)
        tmp.flush()
        os.link(tmp.name, folder / filename)


class EditorHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        path = unquote(urlsplit(self.path).path)
        if not path.startswith("/charts/"):
            return self.send_error(404)
        origins = {f"http://{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        if self.headers.get("Origin") not in origins or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 8 * 1024 * 1024:
                return self.send_error(413)
            save_copy(CHARTS, path.removeprefix("/charts/"), json.loads(self.rfile.read(size)))
        except FileExistsError:
            return self.send_error(409, "A chart with this filename already exists")
        except ValueError:
            return self.send_error(400, "Invalid chart")
        except OSError:
            return self.send_error(500, "Could not create the chart")
        self.send_response(201)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path == "/charts":
            names = sorted(p.name for p in CHARTS.glob("*.json")
                           if p.is_file() and not p.is_symlink())
            data = json.dumps(names).encode()
            self.headers_for("application/json", len(data))
            self.wfile.write(data)
            return

        name = path.removeprefix("/") or "index.html"
        if name in ASSETS:
            file = HERE / name
        else:
            folder, _, name = name.partition("/")
            if not name or Path(name).name != name or "\x00" in name:
                return self.send_error(404)
            if folder == "charts" and name.endswith(".json"):
                file = CHARTS / name
            elif folder == "audio" and Path(name).suffix.lower() in AUDIO_TYPES:
                file = AUDIO / name
            else:
                return self.send_error(404)
        if not file.is_file() or file.is_symlink():
            return self.send_error(404)
        # The browser loads audio as a Blob once for both playback and waveform data.
        with file.open("rb") as stream:
            self.headers_for(mimetypes.guess_type(file.name)[0] or "application/octet-stream",
                             file.stat().st_size)
            try:
                shutil.copyfileobj(stream, self.wfile)
            except (BrokenPipeError, ConnectionResetError):
                pass  # The browser switched charts during a download.

    def headers_for(self, content_type, size):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the editor in your browser")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), EditorHandler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Chart Studio  {url}  (Ctrl+C to stop)", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
