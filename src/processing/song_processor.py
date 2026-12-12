from src.shared.models import StaticSong, StaticNote, ProcessedSong, GameState, SongInputMessage, Lane, HitType, ResponseMessage, BuzzType, BuzzLocation

import threading
import time
from collections import deque
from queue import Queue, Empty

# Amount of time on both ends (before and after) a note's timestamp to be categorized
# as the three types of hits
NICE_RADIUS_NS = 5 * 10 ** 8 # 0.5 seconds
GREAT_RADIUS_NS = 25 * 10 ** 7 # 0.25 seconds
PERFECT_RADIUS_NS = 10 ** 8 # 0.1 seconds

# Points/deductions for NICE, GREAT, PERFECT, and MISS, in order
HIT_POINTS = (100, 200, 500, -25)

# Duration of a hit animation
ANIMATION_DURATION_NS = 5 * 10 ** 8 # 0.5 seconds

# Helper to check if two timestamps overlap enough for a hit
# Returns the type of the hit
def checkHit(target_ns: int, candidate_ns: int) -> HitType:
    diff = abs(target_ns - candidate_ns)

    if diff <= PERFECT_RADIUS_NS:
        return HitType.PERFECT
    if diff <= GREAT_RADIUS_NS:
        return HitType.GREAT
    if diff <= NICE_RADIUS_NS:
        return HitType.NICE

    return HitType.MISS

class SongProcessor:
    song: ProcessedSong

    last_lane: Lane

    game_state: GameState
    game_state_lock: threading.Lock

    song_input_messages: Queue[SongInputMessage]
    message_send_queue: Queue[ResponseMessage | None]

    def __init__(
        self, 
        game_state: GameState, 
        game_state_lock: threading.Lock, 
        song_input_messages: Queue[SongInputMessage],
        message_send_queue: Queue[ResponseMessage | None],
    ):
        self.song = ProcessedSong([])

        self.last_lane = Lane.NONE

        self.game_state = game_state
        self.game_state_lock = game_state_lock

        self.song_input_messages = song_input_messages
        self.message_send_queue = message_send_queue

    def initSongProcessing(self, static_song: StaticSong):
        # Prepare a static song to be processed by creating a ProcessedSong object
        # (separate the song by lane) and setting it as the song attribute
        self.song = ProcessedSong.fromStaticSong(static_song)

    def runSongProcessing(self, song_start_time_ns: int):
        # As long as there is a currently loaded ProcessedSong and the song is active
        # (from the game state), receive messages from the song input messages queue 
        # and use them to update the game state

        # If there is no song loaded, return early
        if not self.song.lanes:
            print("ERROR, runSongProcessing: No song has been loaded")
            return

        while True:
            # Reference for the next song input 
            curr_song_input_message: SongInputMessage

            try:
                curr_song_input_message = self.song_input_messages.get(timeout=0.2)
            except Empty:
                continue

            # Check if the game is over
            with self.game_state_lock:
                if not self.game_state.active:
                    # Reset the ProcesedSong to empty (since it may have been dirtied)
                    self.song = ProcessedSong([])
                    return

            # Process the next song input message in the queue and update the game state
            self.processSongInputMessage(curr_song_input_message, song_start_time_ns)

    # Update the game state based on the song_input_message, using ProcessedSong
    def processSongInputMessage(self, song_input_message: SongInputMessage, song_start_time_ns: int):
        hit_type: HitType = HitType.MISS # Type of hit to display, if the button was pressed
        new_points: int = 0 # Points to add/subtract from the score
        press_event: bool = False # Whether or not there was a press event for this message
        hide_id: int = 0 # ID of the note to hide if it was hit

        message_time_ns = song_input_message.received_time_ns - song_start_time_ns # Time local to the song start

        # Check if there was a press
        if song_input_message.event_pressed and song_input_message.lane != Lane.NONE:
            press_event = True

            # Check if the press was a hit
            lane_notes = self.song.lanes[song_input_message.lane]

            # Remove notes until the time of the press is less than the time of the next note
            prior_note: StaticNote | None = None

            while lane_notes and lane_notes[-1].timestamp <= message_time_ns:
                prior_note = lane_notes.pop()

            # Check the prior note for a hit
            if prior_note is not None:
                hit_type = checkHit(prior_note.timestamp, message_time_ns)
                hide_id = prior_note.id

            # If prior note was not hit, check the next note (if it exists)
            if lane_notes and hit_type == HitType.MISS:
                hit_type = checkHit(lane_notes[-1].timestamp, message_time_ns)

                # Remove the note from the lane if it was hit, so that it cannot be hit twice
                if hit_type != HitType.MISS:
                    hide_id = lane_notes[-1].id
                    lane_notes.pop()

            new_points = HIT_POINTS[hit_type]

            # Send a buzz back to the player
            buzz_message = ResponseMessage(
                address=song_input_message.sender_address,
                buzz_location=BuzzLocation.ARM,
                buzz_type=BuzzType(hit_type)
            )

            self.message_send_queue.put(buzz_message)

        # Update game state data
        with self.game_state_lock:

            # Update the lane that the chair is pointing in
            self.game_state.hovered_lane = song_input_message.lane

            # Update whether lanes are pressed or not
            if self.last_lane != Lane.NONE:
                self.game_state.lane_states[self.last_lane].pressed = False
            if song_input_message.lane != Lane.NONE: 
                self.game_state.lane_states[song_input_message.lane].pressed = song_input_message.pressed

            # Update the score
            self.game_state.score += new_points

            # (On Press) Update hit data for a lane
            if press_event:
                # If there was a hit, mark the note to be removed from the display
                if hit_type != HitType.MISS:
                    self.game_state.hide_ids.append(hide_id)
                # Update the hit type for a lane, so long as its current animation has ended
                # Otherwise, suppress the animation
                lane_state = self.game_state.lane_states[song_input_message.lane]

                if lane_state.hit_animation_end_ns <= message_time_ns:
                    lane_state.hit_type = hit_type
                    lane_state.hit_animation_end_ns = message_time_ns + ANIMATION_DURATION_NS

        # Update persistent state
        self.last_lane = song_input_message.lane