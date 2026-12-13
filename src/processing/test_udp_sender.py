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

    def send_key_message(self, lane: int, pressed: bool):
        payload = struct.pack("<i???", lane, pressed, pressed, not pressed)
        self.socket.sendto(payload, (self.ip, DST_PORT))
        print(f"Sent message {self.ip}:{DST_PORT}")

    def emulate_send(self):
        def on_press(key):
            try:
                if key.char == 'a':
                    self.send_key_message(0, True)
                elif key.char == 's':
                    self.send_key_message(1, True)
                elif key.char == 'd':
                    self.send_key_message(2, True)
                elif key.char == 'f':
                    self.send_key_message(3, True)
            except:
                if key == Key.esc:
                    return False

        with keyboard.Listener(on_press=on_press) as listener:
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