# Library of static songs

from .models import StaticNote, StaticSong, Lane

from pathlib import Path
import json

# Get all songs saved as JSON
json_dir = Path(__file__).resolve().parent / "song_jsons"
json_files = sorted(json_dir.glob("*.json"))  # sorted, so songs are always listed in the same order
json_data = []

for fname in json_files:
    with open(fname, "r") as f:
        json_data.append(json.load(f))

STATIC_LIBRARY: tuple[StaticSong, ...] = tuple(StaticSong.from_dict(data) for data in json_data)
