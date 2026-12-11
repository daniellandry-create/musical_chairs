from dataclasses import dataclass, field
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

@dataclass
class DisplayedSong:
    # note_bank:
    # - Notes not yet on screen, sorted so the earliest timestamp is at the end
    # - The next note to appear is note_bank[-1]; pop() removes it in O(1)
    note_bank: list[DisplayedNote]
    # viewable_notes:
    # - Notes currently on screen, starts empty
    viewable_notes: deque[DisplayedNote] = field(default_factory=deque)

    @classmethod
    def create_displayedSong(cls, static_song: StaticSong) -> "DisplayedSong":
        return cls([DisplayedNote(n) for n in static_song.notes])

    def spawn_notes(self, song_time_ms: int, lead_time_ms: int) -> None:
        # Move notes from the bank onto the screen once they are within
        # lead_time_ms of being hit (timestamp - lead_time <= current song time)
        while self.note_bank and self.note_bank[-1].static_note.timestamp - lead_time_ms <= song_time_ms:
            self.viewable_notes.append(self.note_bank.pop())

    def drop_passed_notes(self, song_time_ms: int, miss_window_ms: int) -> None:
        # Remove notes more than miss_window_ms past their hit time (plus any hold).
        # viewable_notes is in time order, so the oldest note is always on the left.
        while self.viewable_notes:
            note = self.viewable_notes[0].static_note
            if song_time_ms - (note.timestamp + note.duration) <= miss_window_ms:
                break
            self.viewable_notes.popleft()

    