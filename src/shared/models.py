from dataclasses import dataclass, field, asdict, replace
from enum import IntEnum
from typing import Self
from collections import deque
import json

NS_PER_MIN = 60 * 10 ** 9

# Difficulties a song can be listed under in the menu, easiest first
DIFFICULTIES = ("Easy", "Medium", "Hard")

# ----------------------------------------
# Song Datatypes
# ----------------------------------------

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
    # id:
    # - Unique id within the song of this note
    id: int

@dataclass
class DisplayedNote:
    static_note: StaticNote
    # display: whether to draw the note itself (False once it has been hit)
    display: bool = True
    # tail_display: whether to draw an extended note's tail (False once it has been released)
    tail_display: bool = True

@dataclass(frozen=True)
class StaticSong:
    # name:
    # - Name of the song
    name: str
    # notes:
    # - Sorted tuple (immutable) of notes, with the smallest timestamps apearing at the end
    # - Can get the next potential note to be played with notes[-1]
    notes: tuple[StaticNote, ...]
    # audio_file:
    # - Name of the song's music file in src/processing/mp3s
    audio_file: str = ""
    # difficulty:
    # - Which difficulty the song is listed under in the menu (one of DIFFICULTIES)
    difficulty: str = "Medium"
    # album_cover:
    # - Name of the song's cover image in src/graphics/assets/images/album_covers ("" for none)
    album_cover: str = ""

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
                quantized_duration,
                note.id
            ))

        # Keep the song's other details (name, audio file, difficulty, album cover)
        return replace(song, notes=tuple(notes))

    @classmethod
    def from_dict(cls, data):
        return cls(
            name=data["name"],
            notes=tuple(
                StaticNote(
                    timestamp=note["timestamp"],
                    lane=Lane(note["lane"]),
                    duration=note["duration"],
                    id=note["id"]
                )
                for note in data["notes"]
            ),
            audio_file=data.get("audio_file", ""),
            difficulty=data.get("difficulty", "Medium"),
            album_cover=data.get("album_cover", ""),
        )

    def saveToJSON(self, fname: str):
        if not fname.endswith(".json"):
            fname += ".json"

        with open(fname, "w") as f:
            json.dump(asdict(self), f, indent=4)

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
    def fromStaticSong(cls, song: StaticSong):
        note_bank = [DisplayedNote(static_note, True) for static_note in reversed(song.notes)]
        viewable_notes = deque([])

        return cls(note_bank, viewable_notes)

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

@dataclass
class ProcessedSong:
    # One stack per lane with the notes to be played, in order
    lanes: list[list[StaticNote]]

    @classmethod
    def fromStaticSong(cls, song: StaticSong):
        # Create an empty stack for each of the four lanes
        lanes = [[] for _ in range(4)]

        # Reverse the notes of the song, so that way the last notes get
        # pushed to the stack first
        for note in reversed(song.notes):
            if note.lane != Lane.NONE:
                lanes[note.lane].append(note)

        return cls(lanes)

# ----------------------------------------
# Game State Datatypes
# ----------------------------------------

class HitType(IntEnum):
    NICE = 0
    GREAT = 1
    PERFECT = 2
    MISS = 3

@dataclass
class LaneState:
    # Whether the button in the lane is pressed or not
    pressed: bool = False
    # Time in nanoseconds to end a hit animation
    hit_animation_end_ns: int = 0
    # Type of the hit animation in this lane (None until the lane's first press)
    hit_type: HitType | None = None

@dataclass
class GameState:
    # If the game is currently active
    active: bool = False
    # Current score earned
    score: int = 0
    # Number of players chosen in the menu (not used yet)
    num_players: int = 1

    # Lane that the chair is currently hovering over
    hovered_lane: Lane = Lane.NONE
    # What to display in each of the lanes currently
    lane_states: list[LaneState] = field(default_factory=lambda: [LaneState() for _ in range(4)])

    # IDs of notes that have been hit and should be hidden
    hide_ids: list[int] = field(default_factory=list)
    # IDs of extended notes that have been released, so their tails should be hidden
    release_ids: list[int] = field(default_factory=list)

    # Whether the chair faces backwards, into the zone used to exit a song
    facing_back: bool = False
    # When the player started holding the button while facing backwards (monotonic ns),
    # or None if they aren't. Held long enough, this exits the song.
    exit_hold_start_ns: int | None = None

    # Hit stats for the song, shown during it (streak) and on the results screen after it
    # streak: notes hit in a row. A miss (a mistimed press, a bad release or a skipped note) resets it.
    streak: int = 0
    best_streak: int = 0
    # Number of notes whose head was hit
    notes_hit: int = 0
    # Count of each judgement, indexed by HitType. Skipped notes count as MISS.
    hit_counts: list[int] = field(default_factory=lambda: [0] * len(HitType))

    def reset_for_song(self):
        # Clear everything left over from the last song. The lane the chair points at is kept,
        # since the chair hasn't moved.
        self.score = 0
        self.lane_states = [LaneState() for _ in range(4)]
        self.hide_ids.clear()
        self.release_ids.clear()
        self.exit_hold_start_ns = None
        self.streak = 0
        self.best_streak = 0
        self.notes_hit = 0
        self.hit_counts = [0] * len(HitType)

@dataclass(frozen=True)
class SongResults:
    # How a finished song went, for the results screen
    score: int
    hit_counts: tuple[int, ...]  # Count of each judgement, indexed by HitType
    notes_hit: int
    total_notes: int
    best_streak: int

# ----------------------------------------
# ESP32 Message Datatypes
# ----------------------------------------

@dataclass(frozen=True)
class SongInputMessage:
    # What lane the chair is pointing towards
    lane: Lane
    # Whether the button is pressed or not
    pressed: bool
    # (Event) Whether a button was just pressed
    event_pressed: bool
    # (Event) Whether a button was just released
    event_released: bool
    # What time the message was received at
    received_time_ns: int
    # IP address of the ESP32 that sent the message
    sender_address: tuple[str, int]
    # Whether the chair faces backwards. During a song that's the exit zone, not a lane.
    facing_back: bool = False

class BuzzLocation(IntEnum):
    NONE = 0
    ARM = 1
    BACK = 2

class BuzzType(IntEnum):
    NICE = 0
    GREAT = 1
    PERFECT = 2
    MISS = 3

@dataclass(frozen=True)
class ResponseMessage:
    # What ESP32 address the message should be sent to
    address: tuple[str, int]
    # Where a buzz should be played
    buzz_location: BuzzLocation
    # What type of buzz should be played
    buzz_type: BuzzType