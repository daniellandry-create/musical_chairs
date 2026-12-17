from src.shared.models import Lane, GameState, SongInputMessage, ResponseMessage

import logging
import socket
import threading
import struct
import time
from enum import Enum
from queue import Queue

UDP_PORT = 8888
BUFFER_SIZE = 1024

"""
ESP32 Message Format:

- lane_int: An integer corresponding to the lane that the chair is pointing towards (maps to Lane enum)
- pressed: A boolean indicating if the capacitive touch sensor is currently pressed
- event_pressed: (Event) A boolean indicating if the capacitive touch sensor was just pressed
- event_released: (Event) A boolean indicating if the capacitive touch sensor was just released

"""

UDP_DATA_FMT = "<i????"

# Helper to get the IP address of the device
def get_ip_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80)) # no packet is sent; just picks a route
        return s.getsockname()[0]
    except OSError:
        return "unknown"
    finally:
        s.close()

# Enum for the type of message that is received
class MessageType(Enum):
    NONE = -1
    SONG = 0
    MENU = 1

class ESPHandler:
    udp_port: int
    
    buffer_size: int

    udp_data_fmt: str
    udp_data_size: int

    udp_socket: socket.socket

    game_state: GameState
    game_state_lock: threading.Lock

    song_input_messages: Queue[SongInputMessage]
    menu_input_messages: Queue[SongInputMessage]
    message_send_queue: Queue[ResponseMessage | None]

    stop_receiving: threading.Event

    def __init__(
        self, 
        game_state: GameState, 
        game_state_lock: threading.Lock, 
        song_input_messages: Queue[SongInputMessage],
        menu_input_messages: Queue[SongInputMessage],
        message_send_queue: Queue[ResponseMessage | None]
    ):
        self.udp_port = UDP_PORT

        self.buffer_size = BUFFER_SIZE

        self.udp_data_fmt = UDP_DATA_FMT
        self.udp_data_size = struct.calcsize(self.udp_data_fmt)

        self.game_state = game_state
        self.game_state_lock = game_state_lock

        self.song_input_messages = song_input_messages
        self.menu_input_messages = menu_input_messages
        self.message_send_queue = message_send_queue

        self.stop_receiving = threading.Event()

        # AF_INET - Address family IPv4, meaning that socket will use 4-part IP address
        # SOCK_DGRAM = Socket type is Datagram (UDP instead of TCP)
        self.udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_socket.bind(('', self.udp_port)) # Binds socket to port
        self.udp_socket.settimeout(0.2) # Timeout on receiving data, so that the thread termination event can be checked

        print(f"ESPHandler intialized : {get_ip_address()}:{self.udp_port}")

    def run_receive(self):
        # Run the ESPHandler receive loop indefinitely, constantly checking for new UDP messages and
        # forwarding them to the correct queue

        print("Running receiver")

        while not self.stop_receiving.is_set():
            # Waits until one UDP packet arrives on the socket, then returns that packet’s contents and sender’s address.
            try:
                data, addr = self.udp_socket.recvfrom(BUFFER_SIZE) 
            except socket.timeout:
                continue

            print("Received message")
    
            # Ignore malformed packets
            if len(data) != self.udp_data_size:
                continue

            # Mark the time that the packet was received
            received_time_ns = time.monotonic_ns()
            
            # Parse received data
            # struct.unpack() turns data in primitive python data types using FMT, a string defining expected layout of data
            lane_int, pressed, event_pressed, event_released, facing_back = struct.unpack(self.udp_data_fmt, data)

            # Convert the lane integer into a lane object
            if lane_int < -1 or lane_int > 3:
                lane_int = -1
    
            lane = Lane(lane_int)

            # Debug log
            print(f"Received from {addr}:\n  - Lane {lane}\n  - Pressed? {pressed}\n  - Press Event? {event_pressed}\n  - Release Event? {event_released}")

            # Check the current game state to determine how to interpret the message and which queue to populate it in
            message_type: MessageType = MessageType.NONE

            with self.game_state_lock:
                # A song is playing while the game is active. Otherwise the menu is showing.
                if self.game_state.active:
                    message_type = MessageType.SONG
                else:
                    message_type = MessageType.MENU

            # Create the message object
            input_message = SongInputMessage(
                lane=lane,
                pressed=pressed,
                event_pressed=event_pressed,
                event_released=event_released,
                received_time_ns=received_time_ns,
                sender_address=addr,
                facing_back=facing_back,
            )

            # Forward the message to the correct queue according to its type
            if message_type == MessageType.SONG:
                self.song_input_messages.put(input_message)
            elif message_type == MessageType.MENU:
                self.menu_input_messages.put(input_message)

        # Reset the event
        self.stop_receiving.clear()

    def run_send(self):
        # Run the ESPHandler send loop indefinitely, constantly checking for new response messages and
        # forwarding them via UDP

        print("Run send")

        while True:
            message = self.message_send_queue.get()

            if message is None:
                return

            payload = struct.pack("<ii", message.buzz_location, message.buzz_type)

            try:
                self.udp_socket.sendto(payload, message.address)
            except OSError:
                logging.exception("Could not send ESP32 reply to %s", message.address)