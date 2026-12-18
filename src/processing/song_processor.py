from src.shared.models import StaticSong, StaticNote, ProcessedSong, GameState, PlayerState, SongInputMessage, Lane, HitType, ResponseMessage, BuzzType, BuzzLocation, PLAYER_1, PLAYER_LANE_COUNTS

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

# The motor that buzzes for each drum pad (lane), left to right
DRUM_PAD_BUZZ_LOCATIONS = (BuzzLocation.LEFT_PAD, BuzzLocation.RIGHT_PAD)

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
    # Scores every player's presses against their part of the song, and updates the game state

    # Per player, their part of the song split into lanes
    parts: list[ProcessedSong]

    # Lane the chair (player 1) pointed at in the last message
    last_lane: Lane

    # Per player, per lane, the extended note whose head was hit and is being held (None if there isn't one)
    held_notes: list[list[StaticNote | None]]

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
        self.parts = []

        self.last_lane = Lane.NONE

        self.held_notes = []

        self.game_state = game_state
        self.game_state_lock = game_state_lock

        self.song_input_messages = song_input_messages
        self.message_send_queue = message_send_queue

    def initSongProcessing(self, static_song: StaticSong, num_players: int = 1):
        # Prepare a song to be processed: split each player's part into lanes
        self.parts = [
            ProcessedSong.fromNotes(static_song.part(player), PLAYER_LANE_COUNTS[player])
            for player in range(num_players)
        ]
        self.held_notes = [[None] * PLAYER_LANE_COUNTS[player] for player in range(num_players)]

    def runSongProcessing(self, song_start_time_ns: int):
        # As long as there is a currently loaded song and the song is active (from the game
        # state), receive messages from the song input messages queue and use them to update
        # the game state

        # If there is no song loaded, return early
        if not self.parts:
            print("ERROR, runSongProcessing: No song has been loaded")
            return

        while True:
            # Check if the game is over. Checked even when no messages arrive, so the
            # thread ends promptly when the song does.
            with self.game_state_lock:
                if not self.game_state.active:
                    # Unload the song (its lanes have been used up)
                    self.parts = []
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
        skipped = [0] * len(self.parts)
        for player, part in enumerate(self.parts):
            for lane_notes in part.lanes:
                while lane_notes and lane_notes[-1].timestamp < song_time_ns - NICE_RADIUS_NS:
                    lane_notes.pop()
                    skipped[player] += 1

        if any(skipped):
            with self.game_state_lock:
                for player, count in enumerate(skipped):
                    if count:
                        player_state = self.game_state.players[player]
                        player_state.hit_counts[HitType.MISS] += count
                        player_state.streak = 0

    def scoreEvent(self, player: int, lane: Lane, song_input_message: SongInputMessage, message_time_ns: int):
        # Scores a press, or a release that ends holding an extended note, in one of a
        # player's lanes. Returns (hit type, note whose head was hit or None, ID of the
        # extended note released or None), or None if the message has nothing to score.
        held_notes = self.held_notes[player]

        # Check if there was a press
        if song_input_message.event_pressed:
            hit_type = HitType.MISS
            hit_note: StaticNote | None = None

            # Check if the press was a hit
            lane_notes = self.parts[player].lanes[lane]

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
                held_notes[lane] = hit_note
            else:
                held_notes[lane] = None

            return hit_type, hit_note, None

        # Check if there was a release that ends holding an extended note
        if song_input_message.event_released and held_notes[lane] is not None:
            # Score the release against the note's end, the same way a press is scored against its head
            held_note = held_notes[lane]
            held_notes[lane] = None
            return checkHit(held_note.timestamp + held_note.duration, message_time_ns), None, held_note.id

        return None

    # Update the game state based on the song_input_message, using the player's part of the song
    def processSongInputMessage(self, song_input_message: SongInputMessage, song_start_time_ns: int):
        player = song_input_message.player

        # Ignore a player who isn't in this song (e.g. the drums during a 1-player song)
        if player >= len(self.parts):
            return

        if player == PLAYER_1:
            # Facing backwards is the exit zone, not a lane: presses there don't play notes
            lane = Lane.NONE if song_input_message.facing_back else song_input_message.lane
        else:
            # A drum pad, or Lane.NONE for a heartbeat
            lane = song_input_message.lane if Lane.NONE < song_input_message.lane < PLAYER_LANE_COUNTS[player] else Lane.NONE

        message_time_ns = song_input_message.received_time_ns - song_start_time_ns # Time local to the song start

        scored = None
        if lane != Lane.NONE:
            scored = self.scoreEvent(player, lane, song_input_message, message_time_ns)

        if scored is not None:
            # Send a buzz back to the controller: the chair's arm, or the motor of the drum pad that was hit
            buzz_message = ResponseMessage(
                address=song_input_message.sender_address,
                buzz_location=BuzzLocation.ARM if player == PLAYER_1 else DRUM_PAD_BUZZ_LOCATIONS[lane],
                buzz_type=BuzzType(scored[0])
            )

            self.message_send_queue.put(buzz_message)

        # Update game state data
        with self.game_state_lock:
            player_state = self.game_state.players[player]

            if player == PLAYER_1:
                # Update the lane that the chair is pointing in
                self.game_state.hovered_lane = lane

                # Time how long the button is held while facing backwards, to exit the song
                self.game_state.facing_back = song_input_message.facing_back
                if song_input_message.facing_back and song_input_message.pressed:
                    if self.game_state.exit_hold_start_ns is None:
                        self.game_state.exit_hold_start_ns = song_input_message.received_time_ns
                else:
                    self.game_state.exit_hold_start_ns = None

                # Update whether lanes are pressed or not. The chair points at one lane at a
                # time, so moving to a new lane lets go of the last one.
                if self.last_lane != Lane.NONE:
                    player_state.lane_states[self.last_lane].pressed = False
                if lane != Lane.NONE:
                    player_state.lane_states[lane].pressed = song_input_message.pressed
            elif lane != Lane.NONE:
                # Each drum pad is pressed or not on its own
                player_state.lane_states[lane].pressed = song_input_message.pressed

            # (On Press or Release) Update the score and hit data for the lane
            if scored is not None:
                self.recordHit(player_state, lane, *scored, message_time_ns)

        # Update persistent state
        if player == PLAYER_1:
            self.last_lane = lane

    def recordHit(self, player_state: PlayerState, lane: Lane, hit_type: HitType, hit_note: StaticNote | None, release_id: int | None, message_time_ns: int):
        # Called with the game state lock held
        player_state.score += HIT_POINTS[hit_type]

        # Hit stats: a miss ends the streak, and each note head hit adds to it.
        # A well-timed release of a held note keeps the streak without adding to it.
        player_state.hit_counts[hit_type] += 1
        if hit_type == HitType.MISS:
            player_state.streak = 0
        elif hit_note is not None:
            player_state.notes_hit += 1
            player_state.streak += 1
            player_state.best_streak = max(player_state.best_streak, player_state.streak)

        # If a note's head was hit, mark the note to be removed from the display
        if hit_note is not None:
            player_state.hide_ids.append(hit_note.id)
        # If an extended note was released, mark its tail to be removed from the display
        if release_id is not None:
            player_state.release_ids.append(release_id)
        # Update the hit type for the lane, replacing any animation still playing
        # so that the display always reflects the latest press
        lane_state = player_state.lane_states[lane]
        lane_state.hit_type = hit_type
        lane_state.hit_animation_end_ns = message_time_ns + ANIMATION_DURATION_NS
