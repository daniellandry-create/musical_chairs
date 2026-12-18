from .song_processor import SongProcessor
from .esp_handler import ESPHandler
from .record import spaceUnblock

from src.shared.models import GameState, StaticSong, SongResults, PlayerResults, Lane, MAX_PLAYERS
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

# A controller counts as connected if it sent a message this recently. Both send one at
# least every half second (the chair resends its state; the drums send a heartbeat).
CONNECTED_TIMEOUT_NS = 2 * 10**9

def drain(queue: Queue):
    # Drop any messages waiting in a queue
    while not queue.empty():
        queue.get_nowait()

def run_song(
    song: StaticSong,
    num_players: int,
    game_state: GameState,
    game_state_lock: threading.Lock,
    song_processor: SongProcessor,
    song_input_messages: Queue,
) -> tuple[str, SongResults]:
    # Plays one song, scoring the players' input while it plays.
    # Returns how it ended (see play_level) and how it went (scores and hit stats).
    drain(song_input_messages)
    song_processor.initSongProcessing(song, num_players)

    # Messages go to the song (not the menu) while the game is active
    with game_state_lock:
        game_state.reset_for_song(num_players)
        game_state.active = True

    song_start_time_ns = time.monotonic_ns() + START_TIME_DELAY_NS
    song_processor_thread = threading.Thread(target=song_processor.runSongProcessing, args=(song_start_time_ns,), daemon=True)
    song_processor_thread.start()

    result = play_level(song, num_players, song_start_time_ns, game_state, game_state_lock)

    # Back to the menu: the song processor thread sees this and ends
    with game_state_lock:
        game_state.active = False
    song_processor_thread.join()

    # Read once the song processor has stopped, so the stats are final
    with game_state_lock:
        results = SongResults(
            score=game_state.score,
            players=tuple(
                PlayerResults(
                    score=player_state.score,
                    hit_counts=tuple(player_state.hit_counts),
                    notes_hit=player_state.notes_hit,
                    total_notes=sum(1 for note in song.part(player) if note.lane != Lane.NONE),
                    best_streak=player_state.best_streak,
                )
                for player, player_state in enumerate(game_state.players)
            ),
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

    def controllers_connected() -> tuple[bool, ...]:
        # Whether each player's controller has sent a message recently, for the menu
        now = time.monotonic_ns()
        with game_state_lock:
            return tuple(0 < last_seen and now - last_seen < CONNECTED_TIMEOUT_NS for last_seen in game_state.last_seen_ns)

    chair = ChairInput(menu_input_messages)
    song_index = 0
    num_players = None  # Chosen on the players screen, which opens first
    new_score = None    # (song index, rank, score) of a song just finished, shown on the leaderboard
    results = None      # SongResults of a song just finished, shown on the results screen

    # Alternate between the menus and songs until the player quits
    while True:
        choice = run_menu(chair, song_index, num_players, new_score, results, controllers_connected)
        if choice is None:
            break
        song_index, num_players = choice

        song = STATIC_LIBRARY[song_index]
        result, song_results = run_song(song, num_players, game_state, game_state_lock, song_processor, song_input_messages)

        if result == "quit":
            break

        # Only a song played to the end goes on the leaderboard (the one for its number of players)
        new_score = None
        results = None
        if result == "finished":
            rank = leaderboard.add_score(song.name, song_results.score, num_players)
            new_score = (song_index, rank, song_results.score)
            results = song_results

    # Stop the threads
    esp_handler.stop_receiving.set()
    esp_handler.message_send_queue.put(None)

    pygame.quit()

    print("Done!")
