# Menu shown before a song: pick a difficulty, a song at that difficulty, and the number of players

from src.shared.models import StaticSong, DIFFICULTIES
from src.shared.lib import STATIC_LIBRARY
from src.graphics.main import screen, bg_image, frame_clock, WIDTH, HEIGHT, render_outlined
import pygame

# ----------------------------------------
# Constants
# ----------------------------------------

MAX_PLAYERS = 4

TITLE = "Musical Chairs"

PANEL_WIDTH = round(WIDTH * 0.42)
PANEL_TOP = round(HEIGHT * 0.24)
PANEL_PADDING = round(HEIGHT * 0.035)
PANEL_COLOR = (10, 5, 30, 200)
ROW_HEIGHT = round(HEIGHT * 0.07)
SONG_ROW_HEIGHT = round(HEIGHT * 0.055)
ROW_GAP = round(HEIGHT * 0.02)

TEXT_COLOR = (255, 255, 255)
LABEL_COLOR = (255, 200, 110)       # Same gold as the in-game score label
DIM_TEXT_COLOR = (150, 140, 180)
FOCUS_COLOR = (190, 0, 240)          # Outline around the row being changed with the keyboard
SELECTED_COLOR = (190, 0, 240, 110)  # Fill behind the chosen song
PLAY_COLOR = (40, 200, 90)
PLAY_HOVER_COLOR = (70, 235, 120)
DISABLED_COLOR = (70, 65, 90)
OUTLINE_COLOR = (10, 5, 30)

TITLE_FONT = pygame.font.Font(None, round(HEIGHT * 0.12))
LABEL_FONT = pygame.font.Font(None, round(HEIGHT * 0.035))
VALUE_FONT = pygame.font.Font(None, round(HEIGHT * 0.05))
SONG_FONT = pygame.font.Font(None, round(HEIGHT * 0.042))
HINT_FONT = pygame.font.Font(None, round(HEIGHT * 0.03))

title_image = render_outlined(TITLE_FONT, TITLE, TEXT_COLOR, OUTLINE_COLOR, max(2, round(HEIGHT * 0.005)))

# ----------------------------------------
# Menu
# ----------------------------------------

class Menu:
    # What the player has chosen so far, plus the clickable areas from the last frame drawn

    def __init__(self):
        self.difficulty_index = DIFFICULTIES.index("Medium")
        self.song_index = 0
        self.players = 1
        # Which row the keyboard is on: an index into self.rows()
        self.focus = 0
        # (rect, action) for everything that can be clicked, filled in by draw()
        self.click_targets = []

    def songs(self) -> list[StaticSong]:
        # Songs listed under the chosen difficulty
        difficulty = DIFFICULTIES[self.difficulty_index]
        return [song for song in STATIC_LIBRARY if song.difficulty == difficulty]

    def selected_song(self) -> StaticSong | None:
        songs = self.songs()
        return songs[self.song_index] if songs else None

    def rows(self):
        # The rows the keyboard moves through, top to bottom
        return ["difficulty"] + [("song", i) for i in range(len(self.songs()))] + ["players", "play"]

    # ---- Changing the choices ----

    def change_difficulty(self, step):
        self.difficulty_index = (self.difficulty_index + step) % len(DIFFICULTIES)
        self.song_index = 0

    def change_players(self, step):
        self.players = min(MAX_PLAYERS, max(1, self.players + step))

    def move_focus(self, step):
        rows = self.rows()
        self.focus = min(len(rows) - 1, max(0, self.focus + step))
        # Moving onto a song chooses it
        if isinstance(rows[self.focus], tuple):
            self.song_index = rows[self.focus][1]

    def handle_key(self, key):
        # Returns "play" or "quit" when the menu should close, otherwise None
        row = self.rows()[min(self.focus, len(self.rows()) - 1)]
        if key == pygame.K_ESCAPE:
            return "quit"
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            return "play" if self.selected_song() is not None else None
        if key == pygame.K_UP:
            self.move_focus(-1)
        elif key == pygame.K_DOWN:
            self.move_focus(1)
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            step = 1 if key == pygame.K_RIGHT else -1
            if row == "difficulty":
                self.change_difficulty(step)
            elif row == "players":
                self.change_players(step)
        return None

    def handle_click(self, pos):
        # Returns "play" when the Play button is clicked, otherwise None
        for rect, action in self.click_targets:
            if not rect.collidepoint(pos):
                continue
            kind, value = action
            if kind == "difficulty":
                self.change_difficulty(value)
                self.focus = 0
            elif kind == "song":
                self.song_index = value
                self.focus = 1 + value
            elif kind == "players":
                self.change_players(value)
                self.focus = len(self.rows()) - 2
            elif kind == "play" and self.selected_song() is not None:
                return "play"
        return None

    # ---- Drawing ----

    def draw(self, mouse_pos):
        self.click_targets = []
        rows = self.rows()
        self.focus = min(self.focus, len(rows) - 1)
        songs = self.songs()

        screen.blit(bg_image, (0, 0))
        screen.blit(title_image, title_image.get_rect(center=(WIDTH // 2, round(HEIGHT * 0.13))))

        # Panel sized to fit the rows: labels and choosers, the song list, and the Play button
        song_list_height = max(1, len(songs)) * (SONG_ROW_HEIGHT + ROW_GAP // 2)
        label_height = LABEL_FONT.get_height() + ROW_GAP // 2
        panel_height = (2 * PANEL_PADDING + 3 * (label_height + ROW_GAP) + 2 * ROW_HEIGHT
                        + song_list_height + ROW_HEIGHT + ROW_GAP)
        panel = pygame.Rect(0, PANEL_TOP, PANEL_WIDTH, panel_height)
        panel.centerx = WIDTH // 2
        panel_image = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(panel_image, PANEL_COLOR, panel_image.get_rect(), border_radius=round(HEIGHT * 0.025))
        screen.blit(panel_image, panel)

        inner = panel.inflate(-2 * PANEL_PADDING, -2 * PANEL_PADDING)
        y = inner.top

        # Difficulty: < Medium >
        y = self.draw_label("DIFFICULTY", inner, y)
        row = pygame.Rect(inner.left, y, inner.width, ROW_HEIGHT)
        self.draw_chooser(row, DIFFICULTIES[self.difficulty_index], "difficulty", rows[self.focus] == "difficulty", mouse_pos)
        y = row.bottom + ROW_GAP

        # Songs at that difficulty
        y = self.draw_label("SONG", inner, y)
        if songs:
            for i, song in enumerate(songs):
                row = pygame.Rect(inner.left, y, inner.width, SONG_ROW_HEIGHT)
                self.draw_song_row(row, song, i == self.song_index, rows[self.focus] == ("song", i), mouse_pos)
                self.click_targets.append((row, ("song", i)))
                y = row.bottom + ROW_GAP // 2
        else:
            row = pygame.Rect(inner.left, y, inner.width, SONG_ROW_HEIGHT)
            self.blit_text(SONG_FONT, "No songs at this difficulty yet", DIM_TEXT_COLOR, row.center)
            y = row.bottom + ROW_GAP // 2
        y += ROW_GAP // 2

        # Players: < 1 >
        y = self.draw_label("PLAYERS", inner, y)
        row = pygame.Rect(inner.left, y, inner.width, ROW_HEIGHT)
        self.draw_chooser(row, str(self.players), "players", rows[self.focus] == "players", mouse_pos)
        y = row.bottom + ROW_GAP

        # Play button
        button = pygame.Rect(0, y + ROW_GAP, round(inner.width * 0.5), ROW_HEIGHT)
        button.centerx = inner.centerx
        self.draw_play_button(button, rows[self.focus] == "play", mouse_pos)

        hint = "Up/Down: move   Left/Right: change   Enter: play   Esc: quit"
        self.blit_text(HINT_FONT, hint, DIM_TEXT_COLOR, (WIDTH // 2, panel.bottom + round(HEIGHT * 0.035)))

    def draw_label(self, text, inner, y):
        image = LABEL_FONT.render(text, True, LABEL_COLOR)
        screen.blit(image, image.get_rect(midtop=(inner.centerx, y)))
        return y + image.get_height() + ROW_GAP // 2

    def draw_chooser(self, row, value, kind, focused, mouse_pos):
        # A value with clickable arrows either side: < value >
        if focused:
            pygame.draw.rect(screen, FOCUS_COLOR, row, width=3, border_radius=ROW_HEIGHT // 4)
        self.blit_text(VALUE_FONT, value, TEXT_COLOR, row.center)

        arrow_size = ROW_HEIGHT
        for step, text, x in ((-1, "<", row.left + arrow_size // 2), (1, ">", row.right - arrow_size // 2)):
            arrow = pygame.Rect(0, 0, arrow_size, arrow_size)
            arrow.center = (x, row.centery)
            color = LABEL_COLOR if arrow.collidepoint(mouse_pos) else TEXT_COLOR
            self.blit_text(VALUE_FONT, text, color, arrow.center)
            self.click_targets.append((arrow, (kind, step)))

    def draw_song_row(self, row, song, selected, focused, mouse_pos):
        if selected:
            fill = pygame.Surface(row.size, pygame.SRCALPHA)
            pygame.draw.rect(fill, SELECTED_COLOR, fill.get_rect(), border_radius=SONG_ROW_HEIGHT // 4)
            screen.blit(fill, row)
        if focused:
            pygame.draw.rect(screen, FOCUS_COLOR, row, width=3, border_radius=SONG_ROW_HEIGHT // 4)
        color = TEXT_COLOR if selected or row.collidepoint(mouse_pos) else DIM_TEXT_COLOR
        self.blit_text(SONG_FONT, song.name, color, row.center)

    def draw_play_button(self, button, focused, mouse_pos):
        enabled = self.selected_song() is not None
        if not enabled:
            color = DISABLED_COLOR
        elif focused or button.collidepoint(mouse_pos):
            color = PLAY_HOVER_COLOR
        else:
            color = PLAY_COLOR
        pygame.draw.rect(screen, color, button, border_radius=ROW_HEIGHT // 3)
        if focused:
            pygame.draw.rect(screen, TEXT_COLOR, button, width=3, border_radius=ROW_HEIGHT // 3)
        self.blit_text(VALUE_FONT, "PLAY", TEXT_COLOR if enabled else DIM_TEXT_COLOR, button.center)
        self.click_targets.append((button, ("play", None)))

    @staticmethod
    def blit_text(font, text, color, center):
        image = font.render(text, True, color)
        screen.blit(image, image.get_rect(center=center))

def run_menu() -> tuple[StaticSong, int] | None:
    # Show the menu until the player starts a song or quits.
    # Returns the chosen song and number of players, or None to quit.
    menu = Menu()

    while True:
        for event in pygame.event.get():
            result = None
            if event.type == pygame.QUIT:
                result = "quit"
            elif event.type == pygame.KEYDOWN:
                result = menu.handle_key(event.key)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                result = menu.handle_click(event.pos)

            if result == "quit":
                return None
            if result == "play":
                return menu.selected_song(), menu.players

        menu.draw(pygame.mouse.get_pos())
        pygame.display.flip()
        frame_clock.tick(60)
