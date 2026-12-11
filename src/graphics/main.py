# Where the pygame implementation will live

# Example import from shared models
from src.shared.models import StaticNote, StaticSong, DisplayedSong, DisplayedNote, Lane
from src.shared.lib import STATIC_LIBRARY
import pygame
import time
from pathlib import Path
import math

#pygame setup
pygame.init()

# Initialize screen size
# Grab connected HDMI screen's native resolution 
screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
WIDTH, HEIGHT = screen.get_size()
print(f"Screen dimensions: {WIDTH}X{HEIGHT}")

# Start game clock (will be changed to sync with processing.py clock)
clock = pygame.time.Clock()
running = True
TIME_SCALE = 300
# Delta time in seconds since last frame, used for framerate-independent physics like speed of note
dt = 0

# Image setup
bg_image_path = Path("src") / "graphics" / "assets" / "images" / "background1.png"
bg_image = pygame.image.load(bg_image_path)
bg_image = pygame.transform.scale(bg_image, (WIDTH, HEIGHT)) # Mac UI dimensions = 1512 x 982

# Highway geometry, measured from the glowing edge lines in background1.png.
# Stored as fractions of the image (0.0-1.0) so it lines up at any screen size,
# since the background is stretched to fill the screen.
HIGHWAY_TOP = (0.600, 0.429, 0.570)     # (y, left edge x, right edge x) where the highway starts
HIGHWAY_BOTTOM = (1.000, 0.158, 0.843)  # (y, left edge x, right edge x) at the bottom of the screen
HIT_LINE_Y = 0.90                       # where notes should be hit, as a fraction of screen height
NUM_LANES = 4

def highway_edges(y_frac):
    # Left and right highway edges at height y_frac, as fractions of screen width
    top_y, top_left, top_right = HIGHWAY_TOP
    bottom_y, bottom_left, bottom_right = HIGHWAY_BOTTOM
    t = (y_frac - top_y) / (bottom_y - top_y)
    left = top_left + (bottom_left - top_left) * t
    right = top_right + (bottom_right - top_right) * t
    return left, right

def lane_width_px(y_frac):
    # Width in pixels of one lane at height y_frac
    left, right = highway_edges(y_frac)
    return (right - left) / NUM_LANES * WIDTH

def lane_centers_x(y_frac):
    # Pixel x of the center of each lane at height y_frac (a fraction of screen height)
    left, _ = highway_edges(y_frac)
    lane_width = lane_width_px(y_frac)
    return [left * WIDTH + lane_width * (i + 0.5) for i in range(NUM_LANES)]

TOP_Y = HIGHWAY_TOP[0] * HEIGHT
BOTTOM_Y = HIT_LINE_Y * HEIGHT

TOP_LANES_X = lane_centers_x(HIGHWAY_TOP[0])
BOTTOM_LANES_X = lane_centers_x(HIT_LINE_Y)

Z_NEAR = 1.0
Z_FAR = 4.5  # Increase for a steeper camera angle

TRAVEL_TIME = 2.0  # Seconds it takes a note to travel from TOP_Y to BOTTOM_Y
MISS_WINDOW = 0.15 # Seconds past timestamp before removing a missed note

NOTE_LANE_FILL = 0.9  # Note width as a fraction of its lane's width (1.0 = edge to edge)

# Which note image each lane uses, left to right. Swap filenames here to recolor a lane.
IMAGES_DIR = Path("src") / "graphics" / "assets" / "images"
LANE_NOTE_IMAGES = {
    Lane.A: "red_button.png",
    Lane.B: "orange_button.png",
    Lane.C: "purple_button.png",
    Lane.D: "blue_note.png",
}

MAX_NOTE_WIDTH = round(lane_width_px(HIGHWAY_BOTTOM[0]) * NOTE_LANE_FILL)

def load_note_image(filename):
    # Load a note image ONCE and size it as the base for every frame. Each frame
    # scales a fresh copy of this base, so resampling errors never build up. The
    # base is the widest a note can get (bottom of the screen), so per-frame
    # scaling only ever shrinks it, which keeps it sharp.
    image = pygame.image.load(IMAGES_DIR / filename).convert_alpha()
    image = image.subsurface(image.get_bounding_rect(min_alpha=10))  # trim empty margins
    aspect = image.get_height() / image.get_width()
    return pygame.transform.smoothscale(image, (MAX_NOTE_WIDTH, round(MAX_NOTE_WIDTH * aspect)))

# Lane -> its sized base image
note_bases = {lane: load_note_image(filename) for lane, filename in LANE_NOTE_IMAGES.items()}

def lerp(a, b, t):
    return a + (b - a) * t

def to_perspective(t):
    # Converts linear progress t (0.0 -> 1.0) into 3D perspective progress (0.0 -> 1.0)
    z = Z_FAR - t * (Z_FAR - Z_NEAR)
    inv_z = 1.0 / z
    inv_far = 1.0 / Z_FAR
    inv_near = 1.0 / Z_NEAR
    return (inv_z - inv_far) / (inv_near - inv_far)

def draw_note(displayed_note, song_time_ms):
    note = displayed_note.static_note
    seconds_until_hit = (note.timestamp - song_time_ms) / 1000
    # Linear progress: 0.0 at the top (TRAVEL_TIME before the hit), 1.0 at the hit line,
    # slightly above 1.0 while inside the miss window
    t = max(0.0, 1 - seconds_until_hit / TRAVEL_TIME)
    # One perspective value drives position, and size follows from position
    p = to_perspective(t)

    lane = note.lane.value
    x = lerp(TOP_LANES_X[lane], BOTTOM_LANES_X[lane], p)
    y = lerp(TOP_Y, BOTTOM_Y, p)

    # Pick this lane's color, then size it to the lane width at its current height,
    # keeping the image's aspect ratio
    base = note_bases[note.lane]
    note_w = max(1, round(lane_width_px(y / HEIGHT) * NOTE_LANE_FILL))
    note_h = max(1, round(note_w * base.get_height() / base.get_width()))
    img = pygame.transform.smoothscale(base, (note_w, note_h))
    img.set_alpha(t*255)
    screen.blit(img, img.get_rect(center=(x, y)))  # centered on the lane, not top-left


song = STATIC_LIBRARY[0]
displayed_song = DisplayedSong.create_displayedSong(song)
print(f"Now playing: {song.name}")

# Song time 0 starts TRAVEL_TIME after launch, so the first note travels the whole highway
song_start_ms = pygame.time.get_ticks() + TRAVEL_TIME * 1000

while running:

    # poll for events
    # pygame.QUIT event means the user clicked X to close your window
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        # Fullscreen has no close button, so Esc quits
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            running = False

    song_time_ms = pygame.time.get_ticks() - song_start_ms

    # Bring upcoming notes on screen, and remove ones past the miss window
    displayed_song.spawn_notes(song_time_ms, lead_time_ms=TRAVEL_TIME * 1000)
    displayed_song.drop_passed_notes(song_time_ms, miss_window_ms=MISS_WINDOW * 1000)

    screen.blit(bg_image, (0, 0))

    # Draw far notes first so nearer (bigger) notes are drawn on top of them
    for displayed_note in reversed(displayed_song.viewable_notes):
        draw_note(displayed_note, song_time_ms)

    pygame.display.flip()

    # limits FPS to 60
    # dt is delta time in seconds since last frame, used for framerate-independent physics like speed of note
    dt = clock.tick(60)/1000

pygame.quit()
    


