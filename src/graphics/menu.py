# Menus shown between songs, controlled with the chair like a song: turn the chair to
# point at a button (its border lights up), then touch the sensor to select it.
#
# Each button belongs to one or more lanes, laid out left to right like the lanes in a song.

from src.shared.models import Lane, SongInputMessage
from src.shared.lib import STATIC_LIBRARY
from src.shared import leaderboard
from src.graphics.main import screen, bg_image, frame_clock, WIDTH, HEIGHT, render_outlined, LANE_COLORS
from dataclasses import dataclass
from queue import Queue, Empty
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

# ----------------------------------------
# Constants
# ----------------------------------------

TITLE = "Musical Chairs"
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
PANEL_RADIUS = round(HEIGHT * 0.025)

TITLE_FONT = pygame.font.Font(None, round(HEIGHT * 0.12))
HEADING_FONT = pygame.font.Font(None, round(HEIGHT * 0.09))
LABEL_FONT = pygame.font.Font(None, round(HEIGHT * 0.035))
SONG_FONT = pygame.font.Font(None, round(HEIGHT * 0.065))
INFO_FONT = pygame.font.Font(None, round(HEIGHT * 0.04))
ROW_FONT = pygame.font.Font(None, round(HEIGHT * 0.036))
BUTTON_FONT = pygame.font.Font(None, round(HEIGHT * 0.045))
HINT_FONT = pygame.font.Font(None, round(HEIGHT * 0.03))

OUTLINE_PX = max(2, round(HEIGHT * 0.005))
title_image = render_outlined(TITLE_FONT, TITLE, TEXT_COLOR, OUTLINE_COLOR, OUTLINE_PX)
leaderboard_title_image = render_outlined(HEADING_FONT, "Leaderboard", TEXT_COLOR, OUTLINE_COLOR, OUTLINE_PX)

HINT = "Turn the chair to a button, then touch to select        Esc: quit"

# Pages: "main" (choose a song), "confirm" (the pop-up after Play), "leaderboard"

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

def blit_text(font, text, color, center):
    image = font.render(text, True, color)
    screen.blit(image, image.get_rect(center=center))

def draw_panel(top, height, color=PANEL_COLOR) -> pygame.Rect:
    panel = pygame.Rect(0, top, PANEL_WIDTH, height)
    panel.centerx = WIDTH // 2
    surface = pygame.Surface(panel.size, pygame.SRCALPHA)
    pygame.draw.rect(surface, color, surface.get_rect(), border_radius=PANEL_RADIUS)
    screen.blit(surface, panel)
    return panel

def draw_main_menu(song_index, scores: leaderboard.Leaderboard, pointed_lane):
    song = STATIC_LIBRARY[song_index]
    best = leaderboard.top_scores(scores, song.name, 1)

    screen.blit(bg_image, (0, 0))
    screen.blit(title_image, title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * 0.13))))

    panel = draw_panel(round(HEIGHT * 0.3), round(HEIGHT * 0.36))
    x = panel.centerx
    blit_text(LABEL_FONT, f"SONG {song_index + 1} OF {len(STATIC_LIBRARY)}", LABEL_COLOR, (x, panel.top + panel.height * 0.15))
    blit_text(SONG_FONT, song.name, TEXT_COLOR, (x, panel.top + panel.height * 0.38))
    blit_text(INFO_FONT, song.difficulty, DIM_TEXT_COLOR, (x, panel.top + panel.height * 0.58))
    high_score = f"High score: {best[0]['score']:,}" if best else "No scores yet"
    blit_text(INFO_FONT, high_score, LABEL_COLOR, (x, panel.top + panel.height * 0.8))

    draw_buttons(MAIN_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

def draw_confirm(song_index, scores: leaderboard.Leaderboard, pointed_lane):
    # The background, darkened, with a pop-up asking to confirm the song
    song = STATIC_LIBRARY[song_index]
    screen.blit(bg_image, (0, 0))
    screen.blit(title_image, title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * 0.13))))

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
        blit_text(ROW_FONT, f"{rank + 1}", color, (rank_x, y))
        blit_text(ROW_FONT, f"{entry['score']:,}", color, (score_x, y))
        blit_text(ROW_FONT, leaderboard.format_date(entry["date"]), color, (date_x, y))
        y += row_height

    # A new score that didn't make the top 10 is shown under the table
    if new_rank is not None and new_rank >= LEADERBOARD_SIZE:
        blit_text(INFO_FONT, f"Your score: {new_score[2]:,} (#{new_rank + 1})", LABEL_COLOR, (panel.centerx, panel.bottom - row_height))

    draw_buttons(LEADERBOARD_BUTTONS, pointed_lane)
    blit_text(HINT_FONT, HINT, DIM_TEXT_COLOR, (WIDTH // 2, round(HEIGHT * 0.95)))

# ----------------------------------------
# Menu loop
# ----------------------------------------

def run_menu(chair: ChairInput, song_index: int, new_score=None) -> int | None:
    # Shows the menus until the player picks a song to play.
    # Starts on the main menu, or on the leaderboard if new_score is given:
    # (song index, rank, score) for a song just finished, so the player sees where they placed.
    # Returns the index of the song to play in STATIC_LIBRARY, or None to quit.
    chair.clear()
    scores = leaderboard.load_leaderboard()
    page = "leaderboard" if new_score is not None else "main"

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                if page == "main":
                    return None
                page = "main"

        buttons = PAGE_BUTTONS[page]
        for lane in chair.read_presses():
            button = button_for_lane(buttons, lane)
            if button is None:
                continue

            if button.action == "previous":
                song_index = (song_index - 1) % len(STATIC_LIBRARY)
            elif button.action == "next":
                song_index = (song_index + 1) % len(STATIC_LIBRARY)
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
            draw_main_menu(song_index, scores, chair.pointed_lane)
        elif page == "confirm":
            draw_confirm(song_index, scores, chair.pointed_lane)
        else:
            draw_leaderboard(song_index, scores, chair.pointed_lane, new_score)

        pygame.display.flip()
        frame_clock.tick(60)
