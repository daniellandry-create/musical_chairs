from .song_processor import SongProcessor
from .esp_handler import ESPHandler
from .record import spaceUnblock

from src.shared.models import GameState, SongInputMessage, ResponseMessage
from src.shared.lib import STATIC_LIBRARY

import threading
from queue import Queue
from pynput import keyboard
import time
import pygame
from pathlib import Path

START_TIME_DELAY_NS = 3 * 10**9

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
    message_send_queue = Queue()

    game_state.active = True

    song_play_stop_event = threading.Event()

    esp_handler = ESPHandler(
        game_state,
        game_state_lock,
        song_input_messages,
        message_send_queue
    )

    song_processor = SongProcessor(
        game_state,
        game_state_lock,
        song_input_messages,
        message_send_queue
    )

    print("Starting threads...")

    song_start_time_ns = time.monotonic_ns() + START_TIME_DELAY_NS

    song_processor.initSongProcessing(STATIC_LIBRARY[1])

    esp_receive_thread = threading.Thread(target=esp_handler.run_receive, daemon=True)
    esp_send_thread = threading.Thread(target=esp_handler.run_send, daemon=True)
    song_processor_thread = threading.Thread(target=song_processor.runSongProcessing, args=(song_start_time_ns,), daemon=True)
    song_play_thread = threading.Thread(target=play_song, args=(song_start_time_ns, song_play_stop_event), daemon=True)

    esp_receive_thread.start()
    esp_send_thread.start()
    song_processor_thread.start()
    song_play_thread.start()

    with keyboard.Listener(on_press=spaceUnblock) as listener:
        listener.join()

    # Stop the threads
    esp_handler.stop_receiving.set()
    esp_handler.message_send_queue.put(None)
    game_state.active = False
    song_play_stop_event.set()

    time.sleep(3)

    print("Done!")