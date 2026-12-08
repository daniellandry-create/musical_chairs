from dataclasses import dataclass
from enum import Enum
from collections import deque

class Lane(Enum):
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

class DisplayedSong:
    note_bank: list[DisplayedNote]
    viewable_notes: deque[DisplayedNote]