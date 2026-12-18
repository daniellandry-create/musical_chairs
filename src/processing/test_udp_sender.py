# ESP32 Signal Emulator via Keystrokes

from .esp_handler import get_ip_address
from src.shared.models import BuzzLocation, BuzzType

from pynput import keyboard
from pynput.keyboard import Key
import socket
import struct
import threading
import time

DST_PORT = 8888
SRC_PORT = 8887
DST_IP = 0

BUFFER_SIZE = 1024

# Player 1 (the chair): what each key emulates: (lane, facing backwards). a, s, d, f press lanes A-D.
# b presses while facing backwards (the exit zone during a song; hold it 3 seconds to exit).
KEY_POSITIONS = {'a': (0, False), 's': (1, False), 'd': (2, False), 'f': (3, False), 'b': (-1, True)}

# Player 2 (the drums): j and k are the left and right pads. Unlike the chair, both can be held at once.
DRUM_KEYS = {'j': 0, 'k': 1}

# Like the real controllers, resend each one's state this often, so the game shows them as connected
HEARTBEAT_INTERVAL_S = 0.5

PLAYER_1_ID = 1  # Player numbers as sent over the network
PLAYER_2_ID = 2

BUZZ_MESSAGES = ["Nice!", "Great!", "Perfect!", "Miss"]

class Emulator:
    def __init__(self):
        self.ip = get_ip_address()
        self.stop_listening = threading.Event()

        # AF_INET - Address family IPv4, meaning that socket will use 4-part IP address
        # SOCK_DGRAM = Socket type is Datagram (UDP instead of TCP)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('', SRC_PORT)) # Binds socket to port
        self.socket.settimeout(0.2) # Timeout on receiving data, so that the thread termination event can be checked

        # The chair's current state, resent as a heartbeat: (lane, pressed, facing backwards)
        self.chair_state = (-1, False, False)
        self.state_lock = threading.Lock()

    def send_message(self, player_id: int, lane: int, pressed: bool, event_pressed: bool, event_released: bool, facing_back: bool = False):
        # Same layout as the ESP32s' message: player, lane, pressed, press event, release event, facing back
        payload = struct.pack("<ii????", player_id, lane, pressed, event_pressed, event_released, facing_back)
        self.socket.sendto(payload, (self.ip, DST_PORT))

    def send_key_message(self, lane: int, pressed: bool, facing_back: bool = False):
        # A press or release on the chair
        with self.state_lock:
            self.chair_state = (lane, pressed, facing_back)
        self.send_message(PLAYER_1_ID, lane, pressed, pressed, not pressed, facing_back)
        print(f"Sent chair message {self.ip}:{DST_PORT}")

    def send_drum_message(self, pad: int, pressed: bool):
        # A press or release on one of the drum pads
        self.send_message(PLAYER_2_ID, pad, pressed, pressed, not pressed)
        print(f"Sent drum message {self.ip}:{DST_PORT}")

    def send_heartbeats(self):
        # The chair resends its state with no events; the drums send lane -1
        while not self.stop_listening.is_set():
            with self.state_lock:
                lane, pressed, facing_back = self.chair_state
            self.send_message(PLAYER_1_ID, lane, pressed, False, False, facing_back)
            self.send_message(PLAYER_2_ID, -1, False, False, False)
            time.sleep(HEARTBEAT_INTERVAL_S)

    def emulate_send(self):
        held_keys = set()
        # The chair has one button and points one way at a time, so only the
        # most recently pressed key counts as pressed
        current_key = None

        def on_press(key):
            nonlocal current_key

            if key == Key.esc:
                return False

            char = getattr(key, "char", None)

            # Holding a key repeats its press event, so ignore keys already held
            if char in held_keys:
                return

            if char in DRUM_KEYS:
                held_keys.add(char)
                self.send_drum_message(DRUM_KEYS[char], True)
                return

            if char not in KEY_POSITIONS:
                return

            held_keys.add(char)
            current_key = char
            lane, facing_back = KEY_POSITIONS[char]
            self.send_key_message(lane, True, facing_back)

        def on_release(key):
            nonlocal current_key

            char = getattr(key, "char", None)
            was_held = char in held_keys
            held_keys.discard(char)

            if char in DRUM_KEYS and was_held:
                self.send_drum_message(DRUM_KEYS[char], False)
                return

            if char in KEY_POSITIONS and char == current_key:
                current_key = None
                # Letting go of b also counts as turning back around, so the exit notification hides
                lane, _ = KEY_POSITIONS[char]
                self.send_key_message(lane, False)

        with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
            listener.join()

    def debug_listen(self):
        while not self.stop_listening.is_set():
            try:
                data, _ = self.socket.recvfrom(BUFFER_SIZE)
            except socket.timeout:
                continue

            buzz_location_int, buzz_type_int = struct.unpack("<ii", data)

            buzz_location = BuzzLocation(buzz_location_int)
            buzz_type = BuzzType(buzz_type_int)

            # print(f"Received data in emulator: {buzz_location} {buzz_type}")
            if 0 <= buzz_type <= 3:
                where = {BuzzLocation.LEFT_PAD: " (left pad)", BuzzLocation.RIGHT_PAD: " (right pad)"}.get(buzz_location, "")
                print(BUZZ_MESSAGES[buzz_type] + where)

        self.stop_listening.clear()

if __name__ == "__main__":
    emulator = Emulator()

    listener_thread = threading.Thread(target=emulator.debug_listen, daemon=True)
    listener_thread.start()
    heartbeat_thread = threading.Thread(target=emulator.send_heartbeats, daemon=True)
    heartbeat_thread.start()

    print("Chair (player 1): a s d f = lanes A-D, b = facing backwards")
    print("Drums (player 2): j = left pad, k = right pad")
    print("Esc to stop")

    emulator.emulate_send()
    emulator.stop_listening.set()

    time.sleep(2)