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

# What each key emulates: (lane, facing backwards). a, s, d, f press lanes A-D.
# b presses while facing backwards (the exit zone during a song; hold it 3 seconds to exit).
KEY_POSITIONS = {'a': (0, False), 's': (1, False), 'd': (2, False), 'f': (3, False), 'b': (-1, True)}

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

    def send_key_message(self, lane: int, pressed: bool, facing_back: bool = False):
        # Same layout as the ESP32's message: lane, pressed, press event, release event, facing back
        payload = struct.pack("<i????", lane, pressed, pressed, not pressed, facing_back)
        self.socket.sendto(payload, (self.ip, DST_PORT))
        print(f"Sent message {self.ip}:{DST_PORT}")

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
            if char not in KEY_POSITIONS or char in held_keys:
                return

            held_keys.add(char)
            current_key = char
            lane, facing_back = KEY_POSITIONS[char]
            self.send_key_message(lane, True, facing_back)

        def on_release(key):
            nonlocal current_key

            char = getattr(key, "char", None)
            held_keys.discard(char)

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
                print(BUZZ_MESSAGES[buzz_type])

        self.stop_listening.clear()

if __name__ == "__main__":
    emulator = Emulator()

    listener_thread = threading.Thread(target=emulator.debug_listen, daemon=True)
    listener_thread.start()

    emulator.emulate_send()
    emulator.stop_listening.set()

    time.sleep(2)