# Menus shown between songs, controlled with the chair like a song: turn the chair to
# point at a button (its border lights up), then touch the sensor to select it.
#
# Each button belongs to one or more lanes, laid out left to right like the lanes in a song.

from src.shared.models import Lane, SongInputMessage, SongResults, HitType
from src.shared.lib import STATIC_LIBRARY
from src.shared import leaderboard
from src.graphics.main import screen, bg_image, frame_clock, WIDTH, HEIGHT, render_outlined, render_logo, game_font, LANE_COLORS, IMAGES_DIR, HIT_LABELS
from dataclasses import dataclass
from functools import cache
from queue import Queue, Empty
from pathlib import Path
from array import array
import math
import random
import pygame

# ----------------------------------------
# Buttons
# ----------------------------------------

@dataclass(frozen=True)
class Button:
    label: str
    lanes: tuple[Lane, ...]  # Lanes that point at this button (neighboring lanes, left to right)
    action: str
    color: tuple[int, int, int] | None = None  # Border color. None uses the lane's color (or gold if it covers several lanes).

MAIN_BUTTONS = (
    Button("Previous Song", (Lane.A,), "previous"),
    Button("Play", (Lane.B,), "play"),
    Button("Leaderboard", (Lane.C,), "leaderboard"),
    Button("Next Song", (Lane.D,), "next"),
)

# Asked after pressing Play. Cancel is on the left half, where the chair already points after
# pressing Play, so starting the song takes a deliberate turn to the right.
CONFIRM_BUTTONS = (
    Button("Cancel", (Lane.A, Lane.B), "cancel", (255, 90, 90)),
    Button("Start Song", (Lane.C, Lane.D), "start", (60, 220, 110)),
)

# Exit covers both middle lanes, so pointing straight ahead leaves the leaderboard
LEADERBOARD_BUTTONS = (
    Button("Previous Song", (Lane.A,), "previous"),
    Button("Exit", (Lane.B, Lane.C), "exit"),
    Button("Next Song", (Lane.D,), "next"),
)

# Shown after finishing a song. Covers every lane, so any direction continues to the leaderboard.
RESULTS_BUTTONS = (
    Button("Continue", (Lane.A, Lane.B, Lane.C, Lane.D), "continue"),
)

# ----------------------------------------
# Constants
# ----------------------------------------

# Title logo: two stacked lines as (text, size)
TITLE_LINES = (("Musical", round(HEIGHT * 0.10)), ("Chairs", round(HEIGHT * 0.19)))
TITLE_Y = 0.14  # Center of the logo, as a fraction of screen height

LEADERBOARD_SIZE = 10  # Scores shown for each song

TEXT_COLOR = (255, 255, 255)
LABEL_COLOR = (255, 200, 110)          # Same gold as the in-game score label
DIM_TEXT_COLOR = (150, 140, 180)
ROW_TEXT_COLOR = (205, 195, 230)       # Leaderboard rows below the top 3
HIGHLIGHT_ROW_COLOR = (190, 0, 240, 110)
PANEL_COLOR = (10, 5, 30, 200)
CONFIRM_SHADE_COLOR = (5, 0, 15, 150)  # Darkens the menu behind the Play pop-up
POPUP_COLOR = (14, 8, 38, 250)
OUTLINE_COLOR = (10, 5, 30)
WIDE_BUTTON_COLOR = (255, 200, 110)    # Border for a button covering more than one lane
BUTTON_DIM = 0.45                      # Border brightness when not pointed at (1.0 = full color)

# Buttons sit in a row of lane-sized columns near the bottom of the screen
BUTTON_MARGIN = round(WIDTH * 0.05)
BUTTON_GAP = round(WIDTH * 0.02)
BUTTON_WIDTH = (WIDTH - 2 * BUTTON_MARGIN - 3 * BUTTON_GAP) / 4
BUTTON_TOP = round(HEIGHT * 0.77)
BUTTON_HEIGHT = round(HEIGHT * 0.12)
BUTTON_RADIUS = round(HEIGHT * 0.02)
BUTTON_BORDER = max(2, round(HEIGHT * 0.003))
BUTTON_LIT_BORDER = max(4, round(HEIGHT * 0.007))
BUTTON_GLOW = round(HEIGHT * 0.025)    # How far the glow spreads around a pointed-at button

PANEL_WIDTH = round(WIDTH * 0.5)
MAIN_PANEL_WIDTH = round(WIDTH * 0.62)  # Wider on the main menu, to fit the album cover beside the text
MAIN_PANEL_TOP = round(HEIGHT * 0.3)
MAIN_PANEL_HEIGHT = round(HEIGHT * 0.36)

# Album cover, on the left of the main menu's song panel
ALBUM_COVERS_DIR = IMAGES_DIR / "album_covers"
COVER_MARGIN = round(HEIGHT * 0.03)
COVER_SIZE = MAIN_PANEL_HEIGHT - 2 * COVER_MARGIN
COVER_RADIUS = round(HEIGHT * 0.012)
COVER_BORDER = max(2, round(HEIGHT * 0.003))
COVER_BORDER_COLOR = (255, 200, 110)  # Same gold as the labels
NO_COVER_COLOR = (30, 22, 55)
PANEL_RADIUS = round(HEIGHT * 0.025)

SLIDE_MS = 250  # How long the song details take to slide over when switching songs

# Leaderboard: rank number and score colors for the top 3
MEDAL_COLORS = ((255, 200, 60), (215, 220, 235), (215, 130, 60))  # Gold, silver, bronze

# Results screen, after finishing a song
RESULTS_HEADING_Y = 0.11              # Center of the heading, as a fraction of screen height
RESULTS_PANEL_TOP = round(HEIGHT * 0.22)
RESULTS_PANEL_HEIGHT = round(HEIGHT * 0.5)
COUNT_UP_MS = 1500                    # How long the numbers take to count up to their final values

# Sound played when the results screen opens: the first of these files found, or else a
# power-chord fanfare made in code
SOUNDS_DIR = Path("src") / "graphics" / "assets" / "sounds"
WIN_SOUND_FILES = ("song_complete.wav", "song_complete.ogg", "song_complete.mp3")
WIN_SOUND_VOLUME = 0.8

HEADING_FONT = game_font(round(HEIGHT * 0.09))
LABEL_FONT = game_font(round(HEIGHT * 0.035))
SONG_FONT = game_font(round(HEIGHT * 0.065))
INFO_FONT = game_font(round(HEIGHT * 0.04))
ROW_FONT = game_font(round(HEIGHT * 0.036))
BUTTON_FONT = game_font(round(HEIGHT * 0.045))
HINT_FONT = game_font(round(HEIGHT * 0.03))
RESULTS_SCORE_FONT = game_font(round(HEIGHT * 0.08))

OUTLINE_PX = max(2, round(HEIGHT * 0.005))
title_image = render_logo(TITLE_LINES)
leaderboard_title_image = render_logo([("Leaderboard", round(HEIGHT * 0.09))], tilt=0)
song_complete_image = render_logo([("Song Complete!", round(HEIGHT * 0.1))])
new_high_score_image = render_logo([("New High Score!", round(HEIGHT * 0.1))])

HINT = "Turn the chair to a button, then touch to select        Esc: quit"

# Pages: "main" (choose a song), "confirm" (the pop-up after Play), "leaderboard",
# "results" (after finishing a song, before its leaderboard)

# ----------------------------------------
# Chair input
# ----------------------------------------

class ChairInput:
    # Reads the chair's messages while a menu is showing: which lane it points at, and its presses

    def __init__(self, messages: Queue[SongInputMessage]):
        self.messages = messages
        self.pointed_lane = Lane.NONE

    def clear(self):
        # Drop presses left over from before the menu opened
        while True:
            try:
                self.messages.get_nowait()
            except Empty:
                return

    def read_presses(self) -> list[Lane]:
        # Reads every new message. Returns the lanes pressed since the last call.
        pressed = []
        while True:
            try:
                message = self.messages.get_nowait()
            except Empty:
                return pressed

            self.pointed_lane = message.lane
            if message.event_pressed and message.lane != Lane.NONE:
                pressed.append(message.lane)

# The buttons on each page of the menu
PAGE_BUTTONS = {
    "main": MAIN_BUTTONS,
    "confirm": CONFIRM_BUTTONS,
    "leaderboard": LEADERBOARD_BUTTONS,
    "results": RESULTS_BUTTONS,
}

def button_for_lane(buttons, lane) -> Button | None:
    return next((button for button in buttons if lane in button.lanes), None)

# ----------------------------------------
# Drawing
# ----------------------------------------

def button_rect(button: Button) -> pygame.Rect:
    # A button fills the columns of its lanes
    first = min(button.lanes)
    count = len(button.lanes)
    left = BUTTON_MARGIN + first * (BUTTON_WIDTH + BUTTON_GAP)
    width = count * BUTTON_WIDTH + (count - 1) * BUTTON_GAP
    return pygame.Rect(round(left), BUTTON_TOP, round(width), BUTTON_HEIGHT)

def button_color(button: Button):
    # A one-lane button takes its lane's color, matching the lanes in a song
    if button.color is not None:
        return button.color
    return LANE_COLORS[button.lanes[0]] if len(button.lanes) == 1 else WIDE_BUTTON_COLOR

def draw_buttons(buttons, pointed_lane):
    for button in buttons:
        rect = button_rect(button)
        color = button_color(button)
        lit = pointed_lane in button.lanes

        # Glow and fill are drawn on a surface of their own so they can be see-through
        surface = pygame.Surface((rect.width + 2 * BUTTON_GLOW, rect.height + 2 * BUTTON_GLOW), pygame.SRCALPHA)
        inner = pygame.Rect(BUTTON_GLOW, BUTTON_GLOW, rect.width, rect.height)
        if lit:
            for step in range(BUTTON_GLOW, 0, -2):
                alpha = round(140 * (1 - step / BUTTON_GLOW) ** 2)
                pygame.draw.rect(surface, (*color, alpha), inner.inflate(2 * step, 2 * step), border_radius=BUTTON_RADIUS + step)
        pygame.draw.rect(surface, PANEL_COLOR, inner, border_radius=BUTTON_RADIUS)
        screen.blit(surface, (rect.left - BUTTON_GLOW, rect.top - BUTTON_GLOW))

        border_color = color if lit else tuple(round(c * BUTTON_DIM) for c in color)
        pygame.draw.rect(screen, border_color, rect, width=BUTTON_LIT_BORDER if lit else BUTTON_BORDER, border_radius=BUTTON_RADIUS)
        blit_text(BUTTON_FONT, button.label, TEXT_COLOR if lit else DIM_TEXT_COLOR, rect.center)

def blit_text(font, text, color, center, surface=None):
    # Draws text centered on a point, on the screen unless another surface is given
    image = font.render(text, True, color)
    (surface or screen).blit(image, image.get_rect(center=center))

def blit_text_fitted(font, text, color, center, max_width, surface=None):
    # Like blit_text, but shrinks text that is wider than max_width (e.g. a long song name)
    image = font.render(text, True, color)
    if image.get_width() > max_width:
        image = pygame.transform.smoothscale_by(image, max_width / image.get_width())
    (surface or screen).blit(image, image.get_rect(center=center))

@cache  # Each cover is loaded once, the first time it is shown
def load_album_cover(filename):
    # A song's cover, cropped to a square with rounded corners and a gold border.
    # Songs without a cover (or whose file is missing) get a plain placeholder square.
    size = (COVER_SIZE, COVER_SIZE)
    cover = pygame.Surface(size, pygame.SRCALPHA)
    path = ALBUM_COVERS_DIR / filename
    if filename and path.is_file():
        image = pygame.image.load(path).convert()
        side = min(image.get_size())
        square = image.subsurface(pygame.Rect(0, 0, side, side).move((image.get_width() - side) // 2, (image.get_height() - side) // 2))
        cover.blit(pygame.transform.smoothscale(square, size), (0, 0))
    else:
        if filename:
            print(f"Album cover not found: {path}")
        cover.fill(NO_COVER_COLOR)
        label = INFO_FONT.render("No Cover", True, DIM_TEXT_COLOR)
        cover.blit(label, label.get_rect(center=cover.get_rect().center))

    # Round the corners: keep only what is inside a rounded rectangle
    corners = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.rect(corners, (255, 255, 255, 255), corners.get_rect(), border_radius=COVER_RADIUS)
    cover.blit(corners, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    pygame.draw.rect(cover, COVER_BORDER_COLOR, cover.get_rect(), width=COVER_BORDER, border_radius=COVER_RADIUS)
    return cover

def draw_panel(top, height, color=PANEL_COLOR, width=PANEL_WIDTH) -> pygame.Rect:
    panel = pygame.Rect(0, top, width, height)
    panel.centerx = WIDTH // 2
    surface = pygame.Surface(panel.size, pygame.SRCALPHA)
    pygame.draw.rect(surface, color, surface.get_rect(), border_radius=PANEL_RADIUS)
    screen.blit(surface, panel)
    return panel

def draw_cover_and_text_area(panel: pygame.Rect, song, surface=None):
    # Draws the song's cover at the left of a panel. Returns the left edge, width and center x
    # of the space to the right of the cover, where the text goes.
    cover = load_album_cover(song.album_cover)
    cover_rect = cover.get_rect(left=panel.left + COVER_MARGIN, centery=panel.centery)
    (surface or screen).blit(cover, cover_rect)
    text_left = cover_rect.right + COVER_MARGIN
    text_width = panel.right - COVER_MARGIN - text_left
    return text_left, text_width, text_left + text_width // 2

def song_details_image(song_index, scores: leaderboard.Leaderboard, size):
    # The main menu panel's contents (cover, song number, name, difficulty, high score),
    # on a see-through surface the size of the panel, so it can slide around inside the panel
    song = STATIC_LIBRARY[song_index]
    best = leaderboard.top_scores(scores, song.name, 1)
    details = pygame.Surface(size, pygame.SRCALPHA)
    area = details.get_rect()

    _, text_width, x = draw_cover_and_text_area(area, song, details)
    blit_text(LABEL_FONT, f"SONG {song_index + 1} OF {len(STATIC_LIBRARY)}", LABEL_COLOR, (x, area.height * 0.15), details)
    blit_text_fitted(SONG_FONT, song.name, TEXT_COLOR, (x, area.height * 0.38), text_width, details)
    blit_text(INFO_FONT, song.difficulty, DIM_TEXT_COLOR, (x, area.height * 0.58), details)
    high_score = f"High score: {best[0]['score']:,}" if best else "No scores yet"
    blit_text(INFO_FONT, high_score, LABEL_COLOR, (x, area.height * 0.8), details)
    return details

def draw_main_menu(song_index, scores: leaderboard.Leaderboard, pointed_lane, slide=None):
    # slide: (start time in ms, direction, previous song index) while switching songs, else None.
    # direction is 1 when going to the previous song (details move right), -1 for the next song.
    screen.blit(bg_image, (0, 0))
    screen.blit(title_image, title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * TITLE_Y))))

    panel = draw_panel(MAIN_PANEL_TOP, MAIN_PANEL_HEIGHT, width=MAIN_PANEL_WIDTH)
    details = song_details_image(song_index, scores, panel.size)

    progress = 1.0 if slide is None else (pygame.time.get_ticks() - slide[0]) / SLIDE_MS
    if progress >= 1.0:
        screen.blit(details, panel)
    else:
        # The old song's details slide out one side while the new one's slide in from the
        # other, both cut off at the panel's edges. Eased, so they slow as they arrive.
        _, direction, old_index = slide
        shift = round(panel.width * (1 - (1 - progress) ** 3)) * direction
        old_details = song_details_image(old_index, scores, panel.size)
        screen.set_clip(panel)
        screen.blit(old_details, panel.move(shift, 0))
        screen.blit(details, panel.move(shift - direction * panel.width, 0))
        screen.set_clip(None)

    draw_buttons(MAIN_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

def draw_confirm(song_index, scores: leaderboard.Leaderboard, pointed_lane):
    # The background, darkened, with a pop-up asking to confirm the song
    song = STATIC_LIBRARY[song_index]
    screen.blit(bg_image, (0, 0))
    screen.blit(title_image, title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * TITLE_Y))))

    shade = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    shade.fill(CONFIRM_SHADE_COLOR)
    screen.blit(shade, (0, 0))

    popup = draw_panel(round(HEIGHT * 0.3), round(HEIGHT * 0.34), POPUP_COLOR)
    pygame.draw.rect(screen, LABEL_COLOR, popup, width=3, border_radius=PANEL_RADIUS)
    x = popup.centerx
    blit_text(INFO_FONT, "Ready to play?", LABEL_COLOR, (x, popup.top + popup.height * 0.2))
    blit_text(SONG_FONT, song.name, TEXT_COLOR, (x, popup.top + popup.height * 0.45))
    blit_text(INFO_FONT, song.difficulty, DIM_TEXT_COLOR, (x, popup.top + popup.height * 0.66))
    blit_text(HINT_FONT, "Turn right and touch to start", DIM_TEXT_COLOR, (x, popup.top + popup.height * 0.85))

    draw_buttons(CONFIRM_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

def draw_leaderboard(song_index, scores: leaderboard.Leaderboard, pointed_lane, new_score):
    # new_score is (song index, rank, score) for a score just set, to highlight it, or None
    song = STATIC_LIBRARY[song_index]
    entries = leaderboard.top_scores(scores, song.name, LEADERBOARD_SIZE)
    new_rank = new_score[1] if new_score is not None and new_score[0] == song_index else None

    screen.blit(bg_image, (0, 0))
    screen.blit(leaderboard_title_image, leaderboard_title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * 0.08))))

    panel = draw_panel(round(HEIGHT * 0.15), round(HEIGHT * 0.57))
    row_height = round(HEIGHT * 0.039)
    blit_text(SONG_FONT, song.name, TEXT_COLOR, (panel.centerx, panel.top + round(HEIGHT * 0.045)))

    # Columns: rank, score, date
    rank_x = panel.left + panel.width * 0.14
    score_x = panel.left + panel.width * 0.45
    date_x = panel.left + panel.width * 0.78
    y = panel.top + round(HEIGHT * 0.105)
    for text, x in (("RANK", rank_x), ("SCORE", score_x), ("DATE", date_x)):
        blit_text(LABEL_FONT, text, LABEL_COLOR, (x, y))
    y += row_height

    if not entries:
        blit_text(INFO_FONT, "No scores yet. Play this song to set one!", DIM_TEXT_COLOR, (panel.centerx, y + row_height))

    for rank, entry in enumerate(entries):
        if rank == new_rank:
            row = pygame.Rect(0, 0, panel.width - 2 * PANEL_RADIUS, row_height)
            row.center = (panel.centerx, y)
            fill = pygame.Surface(row.size, pygame.SRCALPHA)
            pygame.draw.rect(fill, HIGHLIGHT_ROW_COLOR, fill.get_rect(), border_radius=row_height // 4)
            screen.blit(fill, row)
        color = TEXT_COLOR if rank == new_rank or rank < 3 else ROW_TEXT_COLOR
        if rank < len(MEDAL_COLORS):
            # Top 3: the rank on a gold, silver or bronze medal, and the score in that color
            medal_color = MEDAL_COLORS[rank]
            pygame.draw.circle(screen, medal_color, (round(rank_x), round(y)), round(row_height * 0.45))
            blit_text(ROW_FONT, f"{rank + 1}", OUTLINE_COLOR, (rank_x, y))
            blit_text(ROW_FONT, f"{entry['score']:,}", medal_color, (score_x, y))
        else:
            blit_text(ROW_FONT, f"{rank + 1}", color, (rank_x, y))
            blit_text(ROW_FONT, f"{entry['score']:,}", color, (score_x, y))
        blit_text(ROW_FONT, leaderboard.format_date(entry["date"]), color, (date_x, y))
        y += row_height

    # A new score that didn't make the top 10 is shown under the table
    if new_rank is not None and new_rank >= LEADERBOARD_SIZE:
        blit_text(INFO_FONT, f"Your score: {new_score[2]:,} (#{new_rank + 1})", LABEL_COLOR, (panel.centerx, panel.bottom - row_height))

    draw_buttons(LEADERBOARD_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

def draw_results(song_index, results: SongResults, rank, pointed_lane, elapsed_ms):
    # How the song just finished went. rank is its place on the leaderboard (0 = best).
    # elapsed_ms: time since the screen opened, for counting the numbers up.
    song = STATIC_LIBRARY[song_index]
    screen.blit(bg_image, (0, 0))
    heading = new_high_score_image if rank == 0 else song_complete_image
    screen.blit(heading, heading.get_rect(center=(WIDTH // 2, round(HEIGHT * RESULTS_HEADING_Y))))

    panel = draw_panel(RESULTS_PANEL_TOP, RESULTS_PANEL_HEIGHT, width=MAIN_PANEL_WIDTH)
    text_left, text_width, x = draw_cover_and_text_area(panel, song)

    # Numbers count up from 0, slowing as they reach their final values
    counted = 1 - (1 - min(1.0, elapsed_ms / COUNT_UP_MS)) ** 3
    def count(n):
        return round(n * counted)
    def row_y(fraction):
        return panel.top + panel.height * fraction

    blit_text_fitted(SONG_FONT, song.name, TEXT_COLOR, (x, row_y(0.1)), text_width)
    blit_text(LABEL_FONT, "SCORE", LABEL_COLOR, (x, row_y(0.24)))
    blit_text(RESULTS_SCORE_FONT, f"{count(results.score):,}", TEXT_COLOR, (x, row_y(0.36)))

    # Each judgement's count, two to a row: its label (in its color) left of the number
    gap = round(HEIGHT * 0.012)
    for i, hit_type in enumerate((HitType.PERFECT, HitType.GREAT, HitType.NICE, HitType.MISS)):
        text, color = HIT_LABELS[hit_type]
        center_x = text_left + text_width * (0.3 if i % 2 == 0 else 0.75)
        y = row_y(0.53 + 0.12 * (i // 2))
        label = INFO_FONT.render(text, True, color)
        number = INFO_FONT.render(f"{count(results.hit_counts[hit_type])}", True, TEXT_COLOR)
        screen.blit(label, label.get_rect(midright=(center_x - gap, y)))
        screen.blit(number, number.get_rect(midleft=(center_x + gap, y)))

    percent = round(100 * results.notes_hit / results.total_notes) if results.total_notes else 0
    blit_text(INFO_FONT, f"Notes hit: {count(results.notes_hit)} / {results.total_notes}  ({count(percent)}%)", LABEL_COLOR, (x, row_y(0.79)))
    blit_text(INFO_FONT, f"Best streak: {count(results.best_streak)}", LABEL_COLOR, (x, row_y(0.9)))

    draw_buttons(RESULTS_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

def make_fanfare():
    # A short distorted power-chord riff (E5, G5, then a held A5 with a cymbal crash), made
    # from scratch so the game has a win sound even without a sound file.
    # Returns None if the mixer isn't using 16-bit samples, which this builds.
    rate, bits, channels = pygame.mixer.get_init()
    if bits != -16:
        return None

    riff = ((82.41, 0.0, 0.17), (98.0, 0.22, 0.17), (110.0, 0.44, 1.4))  # (root Hz, start s, length s)
    samples = [0.0] * int(rate * 2.0)
    for root, start, length in riff:
        first = int(start * rate)
        held = length > 1.0
        phases = [0.0, 0.0, 0.0]
        for i in range(int(length * rate)):
            t = i / rate
            vibrato = 1 + (0.006 * math.sin(2 * math.pi * 5.5 * t) if held else 0)
            wave = 0.0
            for voice, ratio in enumerate((1.0, 1.5, 2.0)):  # Power chord: root, fifth, octave
                phases[voice] = (phases[voice] + root * ratio * vibrato / rate) % 1.0
                wave += 2 * phases[voice] - 1  # Sawtooth
            wave = math.tanh(wave * 3.0)  # Distortion
            envelope = min(1.0, t / 0.005) * min(1.0, (length - t) / 0.04)
            if held:
                envelope *= math.exp(-t * 1.3)
                wave += random.uniform(-1, 1) * 0.45 * math.exp(-t * 3.5)  # Crash
            samples[first + i] += wave * envelope

    # Soften the fizz with a simple low-pass filter, then convert to 16-bit samples
    out = array("h")
    smoothed = 0.0
    for sample in samples:
        smoothed += 0.3 * (sample - smoothed)
        value = round(max(-1.0, min(1.0, smoothed * 0.55)) * 32767)
        out.extend([value] * channels)
    return pygame.mixer.Sound(buffer=out.tobytes())

@cache  # Loaded (or made) once, the first time a song is finished
def load_win_sound():
    if not pygame.mixer.get_init():
        pygame.mixer.init()
    for filename in WIN_SOUND_FILES:
        path = SOUNDS_DIR / filename
        if path.is_file():
            try:
                return pygame.mixer.Sound(path)
            except pygame.error as error:
                print(f"Couldn't load {path}: {error}")
    return make_fanfare()

def play_win_sound():
    sound = load_win_sound()
    if sound is not None:
        sound.set_volume(WIN_SOUND_VOLUME)
        sound.play()

def stop_win_sound():
    # Fade out a long win sound (e.g. a crowd cheer) when leaving the results screen
    sound = load_win_sound()
    if sound is not None:
        sound.fadeout(500)

# ----------------------------------------
# Menu loop
# ----------------------------------------

def run_menu(chair: ChairInput, song_index: int, new_score=None, results: SongResults | None = None) -> int | None:
    # Shows the menus until the player picks a song to play.
    # Starts on the main menu, or, after a song is finished:
    # - on the results screen if results is given (then the leaderboard)
    # - on the leaderboard if only new_score is given
    # new_score: (song index, rank, score) for a song just finished, so the player sees where they placed.
    # Returns the index of the song to play in STATIC_LIBRARY, or None to quit.
    chair.clear()
    scores = leaderboard.load_leaderboard()
    page = "leaderboard" if new_score is not None else "main"
    slide = None  # Song switch animation on the main menu: see draw_main_menu

    results_opened_ms = 0
    if results is not None:
        page = "results"
        results_opened_ms = pygame.time.get_ticks()
        play_win_sound()

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                if page == "main":
                    return None
                if page == "results":
                    stop_win_sound()
                    page = "leaderboard"
                else:
                    page = "main"

        buttons = PAGE_BUTTONS[page]
        for lane in chair.read_presses():
            button = button_for_lane(buttons, lane)
            if button is None:
                continue

            if button.action in ("previous", "next"):
                direction = 1 if button.action == "previous" else -1
                if page == "main":
                    slide = (pygame.time.get_ticks(), direction, song_index)
                song_index = (song_index - direction) % len(STATIC_LIBRARY)
            elif button.action == "continue":
                stop_win_sound()
                page = "leaderboard"
            elif button.action == "play":
                page = "confirm"
            elif button.action == "start":
                return song_index
            elif button.action == "cancel":
                page = "main"
            elif button.action == "leaderboard":
                page = "leaderboard"
            elif button.action == "exit":
                page = "main"

            # Only act on the first press each frame, so one press can't also select a button on the next page
            break

        if page == "main":
            draw_main_menu(song_index, scores, chair.pointed_lane, slide)
        elif page == "results":
            rank = new_score[1] if new_score is not None else None
            draw_results(song_index, results, rank, chair.pointed_lane, pygame.time.get_ticks() - results_opened_ms)
        elif page == "confirm":
            draw_confirm(song_index, scores, chair.pointed_lane)
        else:
            draw_leaderboard(song_index, scores, chair.pointed_lane, new_score)

        pygame.display.flip()
        frame_clock.tick(60)
