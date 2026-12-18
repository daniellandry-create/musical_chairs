# Library of static songs

from .models import StaticNote, StaticSong, Lane

from dataclasses import replace
from pathlib import Path
import json

# Generated drum parts: no two hits on the same pad closer together than this
GENERATED_DRUM_MIN_GAP_NS = 250_000_000

def generate_drum_part(notes: tuple[StaticNote, ...]) -> tuple[StaticNote, ...]:
    # A drum part for songs without a recorded one, made from player 1's notes so it fits the
    # song's rhythm: each note becomes a hit on the left pad if it's in one of the left two
    # lanes, or the right pad otherwise. Drums are hit, not held, so there are no holds,
    # and hits too close together on one pad are dropped to keep it playable.
    drum_notes = []
    last_hit_ns = {Lane.A: None, Lane.B: None}
    for note in notes:
        if note.lane == Lane.NONE:
            continue
        pad = Lane.A if note.lane in (Lane.A, Lane.B) else Lane.B
        last = last_hit_ns[pad]
        if last is not None and note.timestamp - last < GENERATED_DRUM_MIN_GAP_NS:
            continue
        last_hit_ns[pad] = note.timestamp
        drum_notes.append(StaticNote(note.timestamp, pad, 0, len(drum_notes)))
    return tuple(drum_notes)

def with_drum_part(song: StaticSong) -> StaticSong:
    # The song, with a generated drum part if it doesn't have a recorded one
    if song.drum_notes:
        return song
    return replace(song, drum_notes=generate_drum_part(song.notes), drums_generated=True)

# Get all songs saved as JSON
json_dir = Path(__file__).resolve().parent / "song_jsons"
json_files = sorted(json_dir.glob("*.json"))  # sorted, so songs are always listed in the same order
json_data = []

for fname in json_files:
    with open(fname, "r") as f:
        json_data.append(json.load(f))

STATIC_LIBRARY: tuple[StaticSong, ...] = tuple(with_drum_part(StaticSong.from_dict(data)) for data in json_data)
