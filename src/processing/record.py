from src.shared.models import StaticNote, StaticSong, DisplayedSong, Lane
from src.shared.lib import STATIC_LIBRARY

from pynput import keyboard
from pynput.keyboard import Key

import time
import subprocess
from dataclasses import dataclass
import pygame
from pathlib import Path

TIME_SCALE_FACTOR = 1
MIN_HOLD_NS = 10 ** 8
REFRESH_RATE_S = 1 / 120
MP3_DIR = Path(__file__).resolve().parent / "mp3s"

# Helper to clear the terminal output
def clearConsole():
    subprocess.run(["clear"])

# Helper callback to unblock a keyboard listener on a space press
def spaceUnblock(key):
    if key == Key.space:
        return False

# Starts recording on space key press
# Uses keys a, s, d, f for lanes A-D
# Pressing space again ends the recording
# Returns the recording as a StaticSong
def recordSong(name: str, song_file: str) -> StaticSong:
    curr_song: list[StaticNote] = []
    song_started = False
    start_time = 0
    curr_id = 0

    # Load song audio
    pygame.mixer.init()
    pygame.mixer.music.load(str(MP3_DIR / song_file))

    def recordOnPress(key):
        nonlocal song_started, start_time, curr_id

        if song_started:
            curr_time = (time.time_ns() - start_time) // TIME_SCALE_FACTOR
            lane = Lane.NONE

            try:
                if key.char == 'a':
                    # a has been pressed, log a note in lane A
                    lane = Lane.A
                elif key.char == 's':
                    # s has been pressed, log a note in lane B
                    lane = Lane.B
                elif key.char == 'd':
                    # d has been pressed, log a note in lane C
                    lane = Lane.C
                elif key.char == 'f':
                    # f has been pressed, log a note in lane D
                    lane = Lane.D

                if lane != Lane.NONE:
                    note = StaticNote(
                        curr_time,
                        lane,
                        0,
                        curr_id
                    )

                    curr_song.append(note)
                    curr_id += 1
            except:
                pass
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

    print("Press space to record the song")

    with keyboard.Listener(on_press=recordOnPress) as listener:
        listener.join() # Blocks until a handler returns false

    # Stop song audio
    pygame.mixer.music.stop()

    return StaticSong(name, tuple(curr_song))

@dataclass
class DisplayState:
    release_time: int = 0

    def updateReleaseTime(self, time):
        if self.release_time < time:
            self.release_time = time

# Plays back a simple song, showing when lanes are meant to be pressed
# Using the "_" and "o" characters in the console
def simpleShowSong(static_song: StaticSong, song_file: str):
    # Create a mutable deque version of the song
    song = DisplayedSong.fromStaticSong(static_song)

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

    display_states = {
        Lane.A: DisplayState(),
        Lane.B: DisplayState(),
        Lane.C: DisplayState(),
        Lane.D: DisplayState(),
    }

    curr_time = 0
    prev_string = ""

    while song.note_bank or any([state.release_time > curr_time for state in display_states.values()]):
        curr_time = time.time_ns() - start_time

        # Check for more notes that should be played
        while song.note_bank and song.note_bank[-1].static_note.timestamp < curr_time:
            # Get the note to be played
            note = song.note_bank.pop()

            if note.static_note.lane == Lane.NONE:
                # Skip non-notes
                continue

            # Figure out when to hold it until
            release_time = curr_time + max(note.static_note.duration, MIN_HOLD_NS)
            display_states[note.static_note.lane].updateReleaseTime(release_time)

        display_chars = ["o", "o", "o", "o"]

        # Display the notes
        for i, state in enumerate(display_states.values()):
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

if __name__ == "__main__":
    song_name = input("Song name: ")
    song_file = input("Song file (.mp3): ")
    
    song = recordSong(song_name, song_file)

    clearConsole()
    input("Song recorded! (press enter)")

    if input("Quantize? (y/n)\n") == "y":
        bpm = int(input("BPM: "))
        intervals = int(input("Intervals: "))
        song = StaticSong.quantized(song, bpm, intervals)

    if input("Show song? (y/n)\n") == "y":
        simpleShowSong(song, song_file)
        input("Done playing song (press enter)")

    if input("Save to JSON? (y/n)\n") == "y":
        fname = input("fname: ")
        song.saveToJSON(fname)
