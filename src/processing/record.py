from src.shared.models import StaticNote, StaticSong, DisplayedSong, Lane, PLAYER_1, PLAYER_2, PLAYER_LANE_COUNTS

from pynput import keyboard
from pynput.keyboard import Key

import time
import subprocess
from dataclasses import dataclass, replace
import json
import re
import pygame
from pathlib import Path

TIME_SCALE_FACTOR = 1
MIN_HOLD_NS = 10 ** 8
REFRESH_RATE_S = 1 / 120
MP3_DIR = Path(__file__).resolve().parent / "mp3s"
# Where the game loads songs from
SONG_JSON_DIR = Path(__file__).resolve().parent.parent / "shared" / "song_jsons"

# Keys for each part's lanes, indexed by player
PART_KEYS = (
    {'a': Lane.A, 's': Lane.B, 'd': Lane.C, 'f': Lane.D},  # Player 1, the guitar (the chair)
    {'j': Lane.A, 'k': Lane.B},  # Player 2, the drums: left and right pad
)
PART_NAMES = ("guitar", "drum")  # Each player's part, as written in messages

# Helper to clear the terminal output
def clearConsole():
    subprocess.run(["clear"])

# Helper callback to unblock a keyboard listener on a space press
def spaceUnblock(key):
    if key == Key.space:
        return False

# Records one player's part along to a song's music
# Press space to start the music, the part's keys to log notes (a s d f for the guitar's
# lanes A-D, j k for the left and right drum pads), and space again to stop
# Returns the notes, sorted by time with ids counting up from 0
def recordPart(song_file: str, player: int) -> tuple[StaticNote, ...]:
    keys = PART_KEYS[player]
    notes = []
    song_started = False
    start_time = 0

    # Load song audio
    pygame.mixer.init()
    pygame.mixer.music.load(str(MP3_DIR / song_file))

    def recordOnPress(key):
        nonlocal song_started, start_time

        if song_started:
            curr_time = (time.time_ns() - start_time) // TIME_SCALE_FACTOR
            char = getattr(key, "char", None)

            # Log a note in the lane for that key
            if char in keys:
                notes.append(StaticNote(curr_time, keys[char], 0, len(notes)))

        if key == Key.space:
            if song_started:
                # End the song
                song_started = False
                return False
            else:
                # Start the song
                print("Song starting")
                start_time = time.time_ns()
                # Start song audio
                pygame.mixer.music.play()
                song_started = True

    print(f"Recording the {PART_NAMES[player]} part. Press space to start the music, "
          f"{' '.join(keys)} for the lanes (left to right), and space again to stop")

    with keyboard.Listener(on_press=recordOnPress) as listener:
        listener.join() # Blocks until a handler returns false

    # Stop song audio
    pygame.mixer.music.stop()

    return tuple(notes)

# The song with one player's part replaced by notes, keeping its other part
def withPart(song: StaticSong, player: int, notes: tuple[StaticNote, ...]) -> StaticSong:
    if player == PLAYER_1:
        return replace(song, notes=notes)
    return replace(song, drum_notes=notes, drums_generated=False)

@dataclass
class DisplayState:
    release_time: int = 0

    def updateReleaseTime(self, time):
        if self.release_time < time:
            self.release_time = time

# Plays back one part of a song, showing when its lanes are meant to be pressed
# Using the "_" and "o" characters in the console
def simpleShowSong(notes: tuple[StaticNote, ...], lane_count: int, song_file: str):
    # Create a mutable deque version of the part
    song = DisplayedSong.fromNotes(notes)

    # Load song audio
    pygame.mixer.init()
    pygame.mixer.music.load(str(MP3_DIR / song_file))

    print("Press space to display the song")

    # Block until space key is pressed
    with keyboard.Listener(on_press=spaceUnblock) as listener:
        listener.join()

    clearConsole()

    # Begin displaying the song
    start_time = time.time_ns()

    # Start song audio
    pygame.mixer.music.play()

    display_states = [DisplayState() for _ in range(lane_count)]

    curr_time = 0
    prev_string = ""

    while song.note_bank or any([state.release_time > curr_time for state in display_states]):
        curr_time = time.time_ns() - start_time

        # Check for more notes that should be played
        while song.note_bank and song.note_bank[-1].static_note.timestamp < curr_time:
            # Get the note to be played
            note = song.note_bank.pop()

            if not Lane.NONE < note.static_note.lane < lane_count:
                # Skip non-notes
                continue

            # Figure out when to hold it until
            release_time = curr_time + max(note.static_note.duration, MIN_HOLD_NS)
            display_states[note.static_note.lane].updateReleaseTime(release_time)

        display_chars = ["o"] * lane_count

        # Display the notes
        for i, state in enumerate(display_states):
            if state.release_time > curr_time:
                display_chars[i] = '_'

        display_string = " ".join(display_chars) 

        # Replace the displayed string, as necessary
        if display_string != prev_string:
            print(f"\r{display_string}", end=" ", flush=True)
            prev_string = display_string

    print("\n\nDone with song!")

    # Stop song audio
    pygame.mixer.music.stop()

# Asks a question until the answer is one of the choices
def ask(question: str, choices) -> str:
    while True:
        answer = input(question).strip().lower()
        if answer in choices:
            return answer
        print(f"Please answer one of: {', '.join(choices)}")

# A file name for a song's JSON, from its name: "Beat It" -> beat_it.json
def jsonName(song_name: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "_", song_name.lower()).strip("_") or "song") + ".json"

if __name__ == "__main__":
    # Pick the song: a saved one from the game's library, or a new one
    saved_paths = sorted(SONG_JSON_DIR.glob("*.json"))
    saved_songs = []
    for path in saved_paths:
        with open(path) as f:
            saved_songs.append(StaticSong.from_dict(json.load(f)))

    print("Songs:")
    for i, (path, saved) in enumerate(zip(saved_paths, saved_songs), start=1):
        print(f"  {i}: {saved.name} ({path.name}) - guitar: {len(saved.notes)} notes, drums: {len(saved.drum_notes)} notes")
    print("  n: a new song")
    choice = ask("Record a part for which song? ", [str(i) for i in range(1, len(saved_songs) + 1)] + ["n"])

    if choice == "n":
        song_name = input("Song name: ").strip()
        while True:
            song_file = input(f"Song file (.mp3, in {MP3_DIR}): ").strip()
            if (MP3_DIR / song_file).is_file():
                break
            print(f"No file named {song_file!r} in {MP3_DIR}")
        song = StaticSong(song_name, (), audio_file=song_file)
        json_path = SONG_JSON_DIR / jsonName(song_name)
        if json_path.exists():
            print(f"Note: saving will replace {json_path.name}, which is already a saved song")
    else:
        song = saved_songs[int(choice) - 1]
        json_path = saved_paths[int(choice) - 1]
        if not song.audio_file:
            raise SystemExit(f"{song.name} has no audio file to record along to")

    # Pick the part: each is recorded on its own, and recording one keeps the other
    player = PLAYER_1 if ask("Record which part: guitar (g) or drums (d)? ", ["g", "d"]) == "g" else PLAYER_2
    part_name = PART_NAMES[player]
    if song.part(player):
        print(f"This replaces the {len(song.part(player))} {part_name} notes {song.name} already has")

    notes = recordPart(song.audio_file, player)

    clearConsole()
    print(f"Recorded {len(notes)} {part_name} notes")
    input("Song recorded! (press enter)")

    if ask("Quantize? (y/n)\n", ["y", "n"]) == "y":
        bpm = int(input("BPM: "))
        intervals = int(input("Intervals: "))
        # Only the new part is snapped: the other part stays as it was
        notes = StaticSong.quantize_notes(notes, bpm, intervals)

    if ask("Show part? (y/n)\n", ["y", "n"]) == "y":
        simpleShowSong(notes, PLAYER_LANE_COUNTS[player], song.audio_file)
        input("Done playing part (press enter)")

    song = withPart(song, player, notes)

    if ask(f"Save to {json_path}? (y/n)\n", ["y", "n"]) == "y":
        song.saveToJSON(str(json_path))
        print(f"Saved {song.name}: guitar {len(song.notes)} notes, drums {len(song.drum_notes)} notes")
        if not song.notes:
            print("It has no guitar part yet: record one before playing it")
        elif not song.drum_notes:
            print("It has no drum part yet: the game makes one from the guitar notes until you record one")
