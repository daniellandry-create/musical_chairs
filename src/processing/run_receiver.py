from .song_processor import SongProcessor
from .esp_handler import ESPHandler
from .record import spaceUnblock

from src.shared.models import GameState, StaticSong, SongResults, Lane
from src.shared.lib import STATIC_LIBRARY
from src.shared import leaderboard
from src.graphics.main import play_level
from src.graphics.menu import run_menu, ChairInput

import threading
from queue import Queue
from pynput import keyboard
import time
import pygame
from pathlib import Path

START_TIME_DELAY_NS = 3 * 10**9

def drain(queue: Queue):
    # Drop any messages waiting in a queue
    while not queue.empty():
        queue.get_nowait()

def run_song(
    song: StaticSong,
    game_state: GameState,
    game_state_lock: threading.Lock,
    song_processor: SongProcessor,
    song_input_messages: Queue,
) -> tuple[str, SongResults]:
    # Plays one song, scoring the chair's input while it plays.
    # Returns how it ended (see play_level) and how it went (score and hit stats).
    drain(song_input_messages)
    song_processor.initSongProcessing(song)

    # Messages go to the song (not the menu) while the game is active
    with game_state_lock:
        game_state.reset_for_song()
        game_state.active = True

    song_start_time_ns = time.monotonic_ns() + START_TIME_DELAY_NS
    song_processor_thread = threading.Thread(target=song_processor.runSongProcessing, args=(song_start_time_ns,), daemon=True)
    song_processor_thread.start()

    result = play_level(song, song_start_time_ns, game_state, game_state_lock)

    # Back to the menu: the song processor thread sees this and ends
    with game_state_lock:
        game_state.active = False
    song_processor_thread.join()

    # Read once the song processor has stopped, so the stats are final
    with game_state_lock:
        results = SongResults(
            score=game_state.score,
            hit_counts=tuple(game_state.hit_counts),
            notes_hit=game_state.notes_hit,
            total_notes=sum(1 for note in song.notes if note.lane != Lane.NONE),
            best_streak=game_state.best_streak,
        )

    return result, results

def play_song(song_start_time_ns, stop_event: threading.Event):
    pygame.mixer.init()

    MP3_DIR = Path(__file__).resolve().parent / "mp3s"

    pygame.mixer.music.load(str(MP3_DIR / "eye_of_the_tiger.mp3"))

    while time.monotonic_ns() < song_start_time_ns:
        pass

    pygame.mixer.music.play()

    while not stop_event.is_set():
        time.sleep(0.2)

if __name__ == "__main__":
    game_state = GameState()
    game_state_lock = threading.Lock()
    song_input_messages = Queue()
    menu_input_messages = Queue()
    message_send_queue = Queue()

    # Listen to the chair for the whole session: the menus and the songs both use it
    esp_handler = ESPHandler(
        game_state,
        game_state_lock,
        song_input_messages,
        menu_input_messages,
        message_send_queue
    )

    song_processor = SongProcessor(
        game_state,
        game_state_lock,
        song_input_messages,
        message_send_queue
    )

    print("Starting threads...")

    esp_receive_thread = threading.Thread(target=esp_handler.run_receive, daemon=True)
    esp_send_thread = threading.Thread(target=esp_handler.run_send, daemon=True)
    esp_receive_thread.start()
    esp_send_thread.start()

    chair = ChairInput(menu_input_messages)
    song_index = 0
    new_score = None  # (song index, rank, score) of a song just finished, shown on the leaderboard
    results = None    # SongResults of a song just finished, shown on the results screen

    # Alternate between the menus and songs until the player quits
    while True:
        song_index = run_menu(chair, song_index, new_score, results)
        if song_index is None:
            break

        song = STATIC_LIBRARY[song_index]
        result, song_results = run_song(song, game_state, game_state_lock, song_processor, song_input_messages)

        if result == "quit":
            break

        # Only a song played to the end goes on the leaderboard
        new_score = None
        results = None
        if result == "finished":
            rank = leaderboard.add_score(song.name, song_results.score)
            new_score = (song_index, rank, song_results.score)
            results = song_results

    # Stop the threads
    esp_handler.stop_receiving.set()
    esp_handler.message_send_queue.put(None)

    pygame.quit()

    print("Done!")
