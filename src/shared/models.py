from dataclasses import dataclass, field, asdict, replace
from enum import IntEnum
from typing import Self
from collections import deque
import json

NS_PER_MIN = 60 * 10 ** 9

# Difficulties a song can be listed under in the menu, easiest first
DIFFICULTIES = ("Easy", "Medium", "Hard")

# ----------------------------------------
# Players
# ----------------------------------------

# Players are numbered from 0 inside the game. Over the network (in ESP32 messages) they
# are numbered from 1, so a message with player 0 is clearly malformed.
# - Player 1 (index 0): the chair. Plays the song's main part on four lanes, by turning to
#   point at a lane and touching the sensor. Also controls the menus.
# - Player 2 (index 1): the drums. Plays the song's drum part on two lanes, one touch sensor
#   (pad) per lane. Only in 2-player mode.
PLAYER_1 = 0
PLAYER_2 = 1
MAX_PLAYERS = 2
PLAYER_LANE_COUNTS = (4, 2)        # Lanes each player plays
PLAYER_NAMES = ("Guitar", "Drums")  # Each player's part, as shown in the game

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
    # drum_notes:
    # - Player 2's part in 2-player mode, sorted by timestamp like notes. Lanes are A (left
    #   pad) and B (right pad) only. Empty if no drum part has been recorded; the song
    #   library then generates one (see src/shared/lib.py).
    drum_notes: tuple[StaticNote, ...] = ()
    # drums_generated:
    # - True if drum_notes was generated from notes rather than recorded. Not saved.
    drums_generated: bool = False

    def part(self, player: int) -> tuple[StaticNote, ...]:
        # The notes a player plays: the main part for player 1, the drum part for player 2
        return self.notes if player == PLAYER_1 else self.drum_notes

    @staticmethod
    def quantize_notes(notes: tuple[StaticNote, ...], bpm: int, intervals: int) -> tuple[StaticNote, ...]:
        # Snaps each note's time and duration to the nearest of `intervals` slots per beat
        ns_per_beat = NS_PER_MIN / bpm
        ns_per_interval = ns_per_beat / intervals
        return tuple(
            StaticNote(
                int(round(note.timestamp / ns_per_interval) * ns_per_interval + 0.5),
                note.lane,
                int(round(note.duration / ns_per_interval) * ns_per_interval + 0.5),
                note.id
            )
            for note in notes
        )

    @classmethod
    def quantized(cls, song: Self, bpm: int, intervals: int):
        def quantize(notes):
            return cls.quantize_notes(notes, bpm, intervals)

        # Both parts are snapped to the beat. A generated drum part is left as it is: it was
        # made from the notes before quantizing, so it's made again from the new ones instead.
        if song.drums_generated:
            return replace(song, notes=quantize(song.notes), drum_notes=(), drums_generated=False)
        # Keep the song's other details (name, audio file, difficulty, album cover)
        return replace(song, notes=quantize(song.notes), drum_notes=quantize(song.drum_notes))

    @classmethod
    def from_dict(cls, data):
        def read_notes(notes):
            return tuple(
                StaticNote(
                    timestamp=note["timestamp"],
                    lane=Lane(note["lane"]),
                    duration=note["duration"],
                    id=note["id"]
                )
                for note in notes
            )

        return cls(
            name=data["name"],
            notes=read_notes(data["notes"]),
            audio_file=data.get("audio_file", ""),
            difficulty=data.get("difficulty", "Medium"),
            album_cover=data.get("album_cover", ""),
            drum_notes=read_notes(data.get("drum_notes", [])),
        )

    def saveToJSON(self, fname: str):
        if not fname.endswith(".json"):
            fname += ".json"

        data = asdict(self)
        del data["drums_generated"]
        if self.drums_generated:
            # A generated drum part is made again on loading, so it isn't saved
            data["drum_notes"] = []

        with open(fname, "w") as f:
            json.dump(data, f, indent=4)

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
        return cls.fromNotes(song.notes)

    @classmethod
    def fromNotes(cls, notes):
        # From one player's part of a song (StaticSong.part), sorted by timestamp
        note_bank = [DisplayedNote(static_note, True) for static_note in reversed(notes)]
        return cls(note_bank, deque([]))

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
    def fromNotes(cls, notes: tuple[StaticNote, ...], lane_count: int = 4):
        # Create an empty stack for each lane
        lanes = [[] for _ in range(lane_count)]

        # Reverse the notes, so that way the last notes get pushed to the stack first
        for note in reversed(notes):
            if Lane.NONE < note.lane < lane_count:
                lanes[note.lane].append(note)

        return cls(lanes)

    @classmethod
    def fromStaticSong(cls, song: StaticSong):
        # Player 1's part, on four lanes
        return cls.fromNotes(song.notes, 4)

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
class PlayerState:
    # One player's part of the game state during a song

    # Score this player has earned. The team score is the sum of every player's.
    score: int = 0
    # What to display in each of the player's lanes currently
    lane_states: list[LaneState] = field(default_factory=lambda: [LaneState() for _ in range(4)])

    # IDs of notes that have been hit and should be hidden
    hide_ids: list[int] = field(default_factory=list)
    # IDs of extended notes that have been released, so their tails should be hidden
    release_ids: list[int] = field(default_factory=list)

    # Hit stats for the song, shown during it (streak) and on the results screen after it
    # streak: notes hit in a row. A miss (a mistimed press, a bad release or a skipped note) resets it.
    streak: int = 0
    best_streak: int = 0
    # Number of notes whose head was hit
    notes_hit: int = 0
    # Count of each judgement, indexed by HitType. Skipped notes count as MISS.
    hit_counts: list[int] = field(default_factory=lambda: [0] * len(HitType))

    @classmethod
    def for_player(cls, player: int):
        return cls(lane_states=[LaneState() for _ in range(PLAYER_LANE_COUNTS[player])])

@dataclass
class GameState:
    # If the game is currently active
    active: bool = False
    # Number of players in the current song (1 or 2), chosen in the menu
    num_players: int = 1
    # Each player's state, indexed by player (PLAYER_1, PLAYER_2). One per player in the song.
    players: list[PlayerState] = field(default_factory=lambda: [PlayerState.for_player(PLAYER_1)])

    # Lane that the chair (player 1) is currently hovering over
    hovered_lane: Lane = Lane.NONE

    # Whether the chair faces backwards, into the zone used to exit a song
    facing_back: bool = False
    # When the player started holding the button while facing backwards (monotonic ns),
    # or None if they aren't. Held long enough, this exits the song.
    exit_hold_start_ns: int | None = None

    # When a message was last received from each player's ESP32 (monotonic ns, 0 = never),
    # so the menu can show which controllers are connected
    last_seen_ns: list[int] = field(default_factory=lambda: [0] * MAX_PLAYERS)

    @property
    def score(self) -> int:
        # The team score: every player's score added together
        return sum(player.score for player in self.players)

    def reset_for_song(self, num_players: int = 1):
        # Clear everything left over from the last song. The lane the chair points at is kept,
        # since the chair hasn't moved.
        self.num_players = num_players
        self.players = [PlayerState.for_player(player) for player in range(num_players)]
        self.exit_hold_start_ns = None

@dataclass(frozen=True)
class PlayerResults:
    # How one player's part of a finished song went
    score: int
    hit_counts: tuple[int, ...]  # Count of each judgement, indexed by HitType
    notes_hit: int
    total_notes: int
    best_streak: int

@dataclass(frozen=True)
class SongResults:
    # How a finished song went, for the results screen
    score: int                          # Team score: every player's score added together
    players: tuple[PlayerResults, ...]  # Indexed by player (PLAYER_1, PLAYER_2)

    @property
    def num_players(self) -> int:
        return len(self.players)

# ----------------------------------------
# ESP32 Message Datatypes
# ----------------------------------------

@dataclass(frozen=True)
class SongInputMessage:
    # Which player's ESP32 sent the message (PLAYER_1 or PLAYER_2)
    player: int
    # Player 1: what lane the chair is pointing towards.
    # Player 2: which drum pad was pressed or released (Lane.A = left, Lane.B = right), or
    # Lane.NONE for a heartbeat message with no press or release.
    lane: Lane
    # Whether the button (for player 2, the pad in lane) is pressed or not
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
    # The drum pads' motors. Must match BuzzLocation in drum_controller.ino.
    LEFT_PAD = 3
    RIGHT_PAD = 4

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