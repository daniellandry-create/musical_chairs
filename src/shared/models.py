from dataclasses import dataclass, asdict
from enum import IntEnum
from typing import Self
from collections import deque
import json

NS_PER_MIN = 60 * 10 ** 9

class Lane(IntEnum):
    NONE = -1
    A = 0
    B = 1
    C = 2
    D = 3

@dataclass(frozen=True)
class StaticNote:
    # timestamp:
    # - Milliseconds since start of song
    # - Time when note should be pressed
    # - Time when note should be displayed directly under "presser"
    timestamp: int
    # lane:
    # - Will only be values A-D
    # - Orientation the chair should be in to play the note
    # - Corresponds to where note will be dispayed (left/right translation)
    lane: Lane
    # duration:
    # - Milliseconds the note should be held once pressed
    # - Corresponds to how long the "tail" of the note should be visually
    # - Duration = 0 means no tail, no extra points for holding the note
    duration: int

@dataclass
class DisplayedNote:
    static_note: StaticNote
    display: bool = True

@dataclass(frozen=True)
class StaticSong:
    # name:
    # - Name of the song
    name: str
    # notes:
    # - Sorted tuple (immutable) of notes, with the smallest timestamps apearing at the end
    # - Can get the next potential note to be played with notes[-1]
    notes: tuple[StaticNote, ...]

    @classmethod
    def quantized(cls, song: Self, bpm: int, intervals: int):
        ns_per_beat = NS_PER_MIN / bpm
        ns_per_interval = ns_per_beat / intervals

        notes = []

        for note in song.notes:
            quantized_timestamp = int(round(note.timestamp / ns_per_interval) * ns_per_interval + 0.5)
            quantized_duration = int(round(note.duration / ns_per_interval) * ns_per_interval + 0.5)

            notes.append(StaticNote(
                quantized_timestamp,
                note.lane,
                quantized_duration
            ))

        return cls(song.name, tuple(notes))

    @classmethod
    def from_dict(cls, data):
        return cls(
            name=data["name"],
            notes=tuple(
                StaticNote(
                    timestamp=note["timestamp"],
                    lane=Lane(note["lane"]),
                    duration=note["duration"],
                )
                for note in data["notes"]
            ),
        )

    def saveToJSON(self, fname: str):
        if not fname.endswith(".json"):
            fname += ".json"

        with open(fname, "w") as f:
            json.dump(asdict(self), f, indent=4)


@dataclass
class DisplayedSong:
    # In note_bank, the next note is always at the end (reverse order of StaticSong)
    note_bank: list[DisplayedNote]
    # Most recent notes in viewable_notes are also at the end
    viewable_notes: deque[DisplayedNote]

    @classmethod
    def fromStaticSong(cls, song: StaticSong):
        note_bank = [DisplayedNote(static_note, True) for static_note in reversed(song.notes)]
        viewable_notes = deque([])

        return cls(note_bank, viewable_notes)
