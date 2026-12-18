from src.shared.models import StaticSong, StaticNote, ProcessedSong, GameState, SongInputMessage, Lane, HitType, ResponseMessage, BuzzType, BuzzLocation

import threading
import time
from queue import Queue, Empty

# Amount of time on both ends (before and after) a note's timestamp to be categorized
# as the three types of hits
NICE_RADIUS_NS = 10 ** 8 # 0.1 seconds
GREAT_RADIUS_NS = 7 * 10 ** 7 # 0.07 seconds
PERFECT_RADIUS_NS = 4 * 10 ** 7 # 0.04 seconds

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

def getExtendedNotePoints(target_ns: int, candidate_ns: int, note_duration) -> HitType:
    diff = target_ns - candidate_ns
    score = ratio * HIT_POINTS[HitType.PERFECT]
    return max(score )

class SongProcessor:
    song: ProcessedSong

    last_lane: Lane

    # Per lane, the extended note whose head was hit and is being held (None if there isn't one)
    held_notes: list[StaticNote | None]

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

        self.held_notes = [None] * 4

        self.game_state = game_state
        self.game_state_lock = game_state_lock

        self.song_input_messages = song_input_messages
        self.message_send_queue = message_send_queue

    def initSongProcessing(self, static_song: StaticSong):
        # Prepare a static song to be processed by creating a ProcessedSong object
        # (separate the song by lane) and setting it as the song attribute
        self.song = ProcessedSong.fromStaticSong(static_song)
        self.held_notes = [None] * 4

    def runSongProcessing(self, song_start_time_ns: int):
        # As long as there is a currently loaded ProcessedSong and the song is active
        # (from the game state), receive messages from the song input messages queue 
        # and use them to update the game state

        # If there is no song loaded, return early
        if not self.song.lanes:
            print("ERROR, runSongProcessing: No song has been loaded")
            return

        while True:
            # Check if the game is over. Checked even when no messages arrive, so the
            # thread ends promptly when the song does.
            with self.game_state_lock:
                if not self.game_state.active:
                    # Reset the ProcesedSong to empty (since it may have been dirtied)
                    self.song = ProcessedSong([])
                    return

            # Reference for the next song input 
            curr_song_input_message: SongInputMessage

            try:
                curr_song_input_message = self.song_input_messages.get(timeout=0.2)
            except Empty:
                # No presses are waiting, so any note too late to hit now was skipped
                self.expirePassedNotes(time.monotonic_ns() - song_start_time_ns)
                continue

            # Notes too late to hit by the time of this message were skipped. Uses the
            # message's own time, so a press still in the queue can't lose its note.
            self.expirePassedNotes(curr_song_input_message.received_time_ns - song_start_time_ns)

            # Process the next song input message in the queue and update the game state
            self.processSongInputMessage(curr_song_input_message, song_start_time_ns)

    def expirePassedNotes(self, song_time_ns: int):
        # Remove notes that passed without being pressed (too late to hit even as NICE).
        # Each counts as a miss for the streak and the results screen, but costs no points.
        skipped = 0
        for lane_notes in self.song.lanes:
            while lane_notes and lane_notes[-1].timestamp < song_time_ns - NICE_RADIUS_NS:
                lane_notes.pop()
                skipped += 1

        if skipped:
            with self.game_state_lock:
                self.game_state.hit_counts[HitType.MISS] += skipped
                self.game_state.streak = 0

    # Update the game state based on the song_input_message, using ProcessedSong
    def processSongInputMessage(self, song_input_message: SongInputMessage, song_start_time_ns: int):
        hit_type: HitType = HitType.MISS # Type of hit to display, if the button was pressed or released
        new_points: int = 0 # Points to add/subtract from the score
        timed_event: bool = False # Whether this message is a press, or a release of an extended note, to be scored
        hit_note: StaticNote | None = None # The note whose head was hit by a press
        release_id: int | None = None # ID of the extended note whose hold ended with a release

        # Facing backwards is the exit zone, not a lane: presses there don't play notes
        lane = Lane.NONE if song_input_message.facing_back else song_input_message.lane
        message_time_ns = song_input_message.received_time_ns - song_start_time_ns # Time local to the song start

        # Check if there was a press
        if song_input_message.event_pressed and lane != Lane.NONE:
            timed_event = True

            # Check if the press was a hit
            lane_notes = self.song.lanes[lane]

            # Remove notes until the time of the press is less than the time of the next note
            prior_note: StaticNote | None = None

            while lane_notes and lane_notes[-1].timestamp <= message_time_ns:
                prior_note = lane_notes.pop()

            # Check the prior note for a hit
            if prior_note is not None:
                hit_type = checkHit(prior_note.timestamp, message_time_ns)
                if hit_type != HitType.MISS:
                    hit_note = prior_note

            # If prior note was not hit, check the next note (if it exists)
            if lane_notes and hit_type == HitType.MISS:
                hit_type = checkHit(lane_notes[-1].timestamp, message_time_ns)

                # Remove the note from the lane if it was hit, so that it cannot be hit twice
                if hit_type != HitType.MISS:
                    hit_note = lane_notes.pop()

            # If an extended note's head was hit, the player now holds it until its end.
            # Any other press ends whatever was held in this lane.
            if hit_note is not None and hit_note.duration > 0:
                self.held_notes[lane] = hit_note
            else:
                self.held_notes[lane] = None

        # Check if there was a release that ends holding an extended note
        elif song_input_message.event_released and lane != Lane.NONE and self.held_notes[lane] is not None:
            timed_event = True

            # Score the release against the note's end, the same way a press is scored against its head
            held_note = self.held_notes[lane]
            hit_type = checkHit(held_note.timestamp + held_note.duration, message_time_ns)
            release_id = held_note.id
            self.held_notes[lane] = None

        if timed_event:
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
            self.game_state.hovered_lane = lane

            # Time how long the button is held while facing backwards, to exit the song
            self.game_state.facing_back = song_input_message.facing_back
            if song_input_message.facing_back and song_input_message.pressed:
                if self.game_state.exit_hold_start_ns is None:
                    self.game_state.exit_hold_start_ns = song_input_message.received_time_ns
            else:
                self.game_state.exit_hold_start_ns = None

            # Update whether lanes are pressed or not
            if self.last_lane != Lane.NONE:
                self.game_state.lane_states[self.last_lane].pressed = False
            if lane != Lane.NONE:
                self.game_state.lane_states[lane].pressed = song_input_message.pressed

            # Update the score
            self.game_state.score += new_points

            # (On Press or Release) Update hit data for a lane
            if timed_event:
                # Hit stats: a miss ends the streak, and each note head hit adds to it.
                # A well-timed release of a held note keeps the streak without adding to it.
                self.game_state.hit_counts[hit_type] += 1
                if hit_type == HitType.MISS:
                    self.game_state.streak = 0
                elif hit_note is not None:
                    self.game_state.notes_hit += 1
                    self.game_state.streak += 1
                    self.game_state.best_streak = max(self.game_state.best_streak, self.game_state.streak)

                # If a note's head was hit, mark the note to be removed from the display
                if hit_note is not None:
                    self.game_state.hide_ids.append(hit_note.id)
                # If an extended note was released, mark its tail to be removed from the display
                if release_id is not None:
                    self.game_state.release_ids.append(release_id)
                # Update the hit type for a lane, replacing any animation still playing
                # so that the display always reflects the latest press
                lane_state = self.game_state.lane_states[lane]
                lane_state.hit_type = hit_type
                lane_state.hit_animation_end_ns = message_time_ns + ANIMATION_DURATION_NS

        # Update persistent state
        self.last_lane = lane