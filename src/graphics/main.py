from src.shared.models import StaticNote, StaticSong, DisplayedSong, DisplayedNote, Lane, GameState, HitType
from src.processing.song_processor import ANIMATION_DURATION_NS
import pygame
from dataclasses import replace
import threading
import time
from pathlib import Path
import math

# ----------------------------------------
# Helper Functions
# ----------------------------------------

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

def load_note_image(filename):
    # Load a note image ONCE and size it as the base for every frame. Each frame
    # scales a fresh copy of this base, so resampling errors never build up. The
    # base is the widest a note can get (bottom of the screen), so per-frame
    # scaling only ever shrinks it, which keeps it sharp.
    image = pygame.image.load(IMAGES_DIR / filename).convert_alpha()
    image = image.subsurface(image.get_bounding_rect(min_alpha=10))  # trim empty margins
    aspect = image.get_height() / image.get_width()
    return pygame.transform.smoothscale(image, (MAX_NOTE_WIDTH, round(MAX_NOTE_WIDTH * aspect)))

def lerp(a, b, t):
    return a + (b - a) * t

def to_perspective(t):
    # Converts linear progress t (0.0 -> 1.0) into 3D perspective progress (0.0 -> 1.0)
    z = Z_FAR - t * (Z_FAR - Z_NEAR)
    inv_z = 1.0 / z
    inv_far = 1.0 / Z_FAR
    inv_near = 1.0 / Z_NEAR
    return (inv_z - inv_far) / (inv_near - inv_far)

def track_progress(timestamp, song_time_ns):
    # Linear progress of something due at timestamp: 0.0 at the top, 1.0 at the hit line,
    # slightly above 1.0 while inside the miss window
    return max(0.0, 1 - (timestamp - song_time_ns) / TRAVEL_TIME_NS)

def track_position(lane, t):
    # Screen position of a point in a lane at linear progress t.
    # One perspective value drives position, and size follows from position.
    p = to_perspective(t)
    return lerp(TOP_LANES_X[lane], BOTTOM_LANES_X[lane], p), lerp(TOP_Y, BOTTOM_Y, p)

def draw_note(displayed_note, song_time_ns):
    note = displayed_note.static_note
    t = track_progress(note.timestamp, song_time_ns)
    # A missed extended note stays on the track until its tail ends, but its head goes
    # off like any other note once past the miss window
    if t > MAX_PROGRESS:
        return
    lane = note.lane.value
    x, y = track_position(lane, t)

    # Pick this lane's color, then size it to the lane width at its current height,
    # keeping the image's aspect ratio
    base = note_bases[note.lane]
    note_w = max(1, round(lane_width_px(y / HEIGHT) * NOTE_LANE_FILL))
    note_h = max(1, round(note_w * base.get_height() / base.get_width()))
    img = pygame.transform.smoothscale(base, (note_w, note_h))
    img.set_alpha(t*255)
    screen.blit(img, img.get_rect(center=(x, y)))  # centered on the lane, not top-left

def make_tail_end_image(lane):
    # Build the marker at the end of an extended note's tail: a flat disc in the lane's
    # color with a white rim, at the widest it can get (like the note images)
    width = round(MAX_NOTE_WIDTH * TAIL_END_FILL)
    radius = width * ZONE_SUPERSAMPLE // 2
    image = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    pygame.draw.circle(image, LANE_COLORS[lane], (radius, radius), radius)
    pygame.draw.circle(image, (255, 255, 255), (radius, radius), radius, width=max(1, round(radius * 0.16)))
    return pygame.transform.smoothscale(image, (width, round(width * ZONE_ASPECT)))

def draw_tail(displayed_note, song_time_ns):
    # Draw an extended note's tail: a path down the middle of its lane from the note to
    # a marker showing when to release. While the note is held (its head was hit),
    # the tail starts at the hit line, so it looks like it's being used up.
    note = displayed_note.static_note
    if note.duration <= 0 or not displayed_note.tail_display:
        return

    held = not displayed_note.display
    # If the head was missed, the tail stops at the end of the miss window and runs out there
    t_start = 1.0 if held else min(MAX_PROGRESS, track_progress(note.timestamp, song_time_ns))
    t_end = track_progress(note.timestamp + note.duration, song_time_ns)
    lane = note.lane.value
    color = tuple(round(lerp(c, 255, TAIL_HELD_WHITEN)) for c in LANE_COLORS[lane]) if held else LANE_COLORS[lane]

    if t_end < t_start:
        # The path is drawn as slices, each faded like a note at that point on the track
        edges = []  # (y, left x, right x, alpha) down the tail
        for i in range(TAIL_SLICES + 1):
            t = lerp(t_end, t_start, i / TAIL_SLICES)
            x, y = track_position(lane, t)
            half_width = lane_width_px(y / HEIGHT) * TAIL_LANE_FILL / 2
            edges.append((y, x - half_width, x + half_width, round(min(1.0, t) * TAIL_ALPHA)))

        left = math.floor(min(e[1] for e in edges)) - 1
        top = math.floor(edges[0][0]) - 1
        image = pygame.Surface((math.ceil(max(e[2] for e in edges)) + 2 - left, math.ceil(edges[-1][0]) + 2 - top), pygame.SRCALPHA)
        for (y0, l0, r0, a0), (y1, l1, r1, _) in zip(edges, edges[1:]):
            # Drawn on a surface of its own, so where neighboring slices overlap they don't double up
            points = [(l0 - left, y0 - top), (r0 - left, y0 - top), (r1 - left, y1 - top), (l1 - left, y1 - top)]
            pygame.draw.polygon(image, (*color, a0), points)
        screen.blit(image, (left, top))

    # The end marker, sized and faded like a note at the same point
    x, y = track_position(lane, t_end)
    base = tail_end_bases[note.lane]
    marker_w = max(1, round(lane_width_px(y / HEIGHT) * NOTE_LANE_FILL * TAIL_END_FILL))
    marker = pygame.transform.smoothscale(base, (marker_w, max(1, round(marker_w * base.get_height() / base.get_width()))))
    marker.set_alpha(min(1.0, t_end) * 255)
    screen.blit(marker, marker.get_rect(center=(x, y)))

def make_zone_image(ring_color, fill_color, fill_alpha, glow):
    # Build a timing zone: a ring lying flat on the track that a note fits exactly inside,
    # with a soft halo of fill_color around it if glow is set.
    # Drawn as a circle at ZONE_SUPERSAMPLE times the size, then shrunk (which smooths the
    # edges) and flattened to match the angle the notes are seen from.
    inner_radius = round(ZONE_INNER_WIDTH / 2 * ZONE_SUPERSAMPLE)
    ring_width = round(ZONE_RING_WIDTH * ZONE_SUPERSAMPLE)
    outer_radius = inner_radius + ring_width
    glow_radius = round(outer_radius * ZONE_GLOW_SCALE)
    center = (glow_radius, glow_radius)
    image = pygame.Surface((glow_radius * 2, glow_radius * 2), pygame.SRCALPHA)

    if glow:
        # Shrinking circles that get more opaque towards the ring
        for r in range(glow_radius, outer_radius, -1):
            strength = (glow_radius - r) / (glow_radius - outer_radius)
            pygame.draw.circle(image, (*fill_color, round(220 * strength ** 2)), center, r)

    pygame.draw.circle(image, (*fill_color, fill_alpha), center, outer_radius)
    pygame.draw.circle(image, ring_color, center, outer_radius, width=ring_width)

    width = glow_radius * 2 / ZONE_SUPERSAMPLE
    return pygame.transform.smoothscale(image, (round(width), round(width * ZONE_ASPECT)))

def dim_color(color):
    return tuple(round(c * ZONE_DIM) for c in color)

def zone_image(lane, lane_state, song_time_ns):
    # Pick how a lane's timing zone looks right now
    if lane_state.hit_type is not None and song_time_ns < lane_state.hit_animation_end_ns:
        # Just pressed: show if it was a hit or a miss
        return miss_zones[lane] if lane_state.hit_type == HitType.MISS else hit_zones[lane]
    if lane_state.pressed:
        return lit_zones[lane]
    return dim_zones[lane]

def draw_timing_zones(lane_states, song_time_ns):
    for lane in LANE_COLORS:
        image = zone_image(lane, lane_states[lane], song_time_ns)
        screen.blit(image, image.get_rect(center=(BOTTOM_LANES_X[lane], BOTTOM_Y)))

def make_lane_zone(lane, fill_alpha, outline_alpha):
    # Build a panel lying on the track behind a timing zone, as wide as the lane and
    # narrowing with the track. Returns the image and where its top left corner goes.
    # Drawn at ZONE_SUPERSAMPLE times the size and shrunk, which smooths the edges.
    corners = []
    for y_frac, sides in ((LANE_ZONE_TOP, (0, 1)), (LANE_ZONE_BOTTOM, (1, 0))):
        lane_width = lane_width_px(y_frac)
        for side in sides:
            # Pull each side in slightly to leave a gap between neighboring lanes
            inset = LANE_ZONE_GAP / 2 * (1 - 2 * side)
            corners.append((lane_centers_x(y_frac)[lane] + (side - 0.5 + inset) * lane_width, y_frac * HEIGHT))

    margin = 4  # room for the outline, which is centered on the panel's edge
    left = math.floor(min(x for x, _ in corners)) - margin
    top = math.floor(min(y for _, y in corners)) - margin
    width = math.ceil(max(x for x, _ in corners)) + margin - left
    height = math.ceil(max(y for _, y in corners)) + margin - top

    image = pygame.Surface((width * ZONE_SUPERSAMPLE, height * ZONE_SUPERSAMPLE), pygame.SRCALPHA)
    points = [((x - left) * ZONE_SUPERSAMPLE, (y - top) * ZONE_SUPERSAMPLE) for x, y in corners]
    pygame.draw.polygon(image, (*LANE_COLORS[lane], fill_alpha), points)
    pygame.draw.polygon(image, (*LANE_COLORS[lane], outline_alpha), points, width=2 * ZONE_SUPERSAMPLE)
    return pygame.transform.smoothscale(image, (width, height)), (left, top)

def draw_lane_zones(pointed_lane):
    # Light up the lane the chair is pointed at (Lane.NONE leaves them all dim)
    for lane in LANE_COLORS:
        image, position = lit_lane_zones[lane] if lane == pointed_lane else dim_lane_zones[lane]
        screen.blit(image, position)

def render_outlined(font, text, color, outline_color, outline_px):
    # Render text with an outline, so it stays readable on top of a note of a similar color
    outline = font.render(text, True, outline_color)
    image = pygame.Surface((outline.get_width() + 2 * outline_px, outline.get_height() + 2 * outline_px), pygame.SRCALPHA)
    for step in range(16):
        angle = 2 * math.pi * step / 16
        image.blit(outline, (outline_px + round(outline_px * math.cos(angle)), outline_px + round(outline_px * math.sin(angle))))
    image.blit(font.render(text, True, color), (outline_px, outline_px))
    return image

def draw_hit_labels(lane_states, song_time_ns):
    # Under each recently pressed lane's timing zone, show how well timed the press was.
    # Lasts as long as the zone's green/red flash: pops in large, settles, then fades out.
    for lane in LANE_COLORS:
        lane_state = lane_states[lane]
        remaining_ns = lane_state.hit_animation_end_ns - song_time_ns
        if lane_state.hit_type is None or remaining_ns <= 0:
            continue

        progress = min(1.0, max(0.0, 1 - remaining_ns / ANIMATION_DURATION_NS))
        scale = lerp(HIT_LABEL_POP_SCALE, 1.0, min(1.0, progress / HIT_LABEL_POP_END))
        fade = max(0.0, (progress - HIT_LABEL_FADE_START) / (1 - HIT_LABEL_FADE_START))

        # The labels are rendered at their biggest size, so this only ever shrinks them
        label = pygame.transform.smoothscale_by(hit_labels[lane_state.hit_type], scale / HIT_LABEL_POP_SCALE)
        label.set_alpha(round(255 * (1 - fade)))
        screen.blit(label, label.get_rect(center=(HIT_LABEL_LANES_X[lane], HIT_LABEL_Y * HEIGHT)))

def hide_hit_notes(displayed_song, hit_ids, release_ids):
    # Stop drawing notes the player has hit, and the tails of extended notes they have
    # released. They stay in viewable_notes until drop_passed_notes removes them, like
    # any other note.
    for displayed_note in displayed_song.viewable_notes:
        if displayed_note.static_note.id in hit_ids:
            displayed_note.display = False
        if displayed_note.static_note.id in release_ids:
            displayed_note.tail_display = False

class ScoreDisplay:
    # Draws the score at the top of the screen, bulging whenever it changes
    def __init__(self):
        self.label = SCORE_LABEL_FONT.render("SCORE", True, SCORE_LABEL_COLOR)
        self.panel = pygame.Surface(SCORE_PANEL_SIZE, pygame.SRCALPHA)
        pygame.draw.rect(self.panel, SCORE_PANEL_COLOR, self.panel.get_rect(), border_radius=SCORE_PANEL_SIZE[1] // 5)
        self.bulge_start_ns = None  # None until the score first changes
        self.set_score(0)

    def set_score(self, score):
        self.score = score
        # Rendered at its biggest size, so the bulge only ever shrinks it, which keeps it sharp
        self.number = SCORE_FONT.render(f"{score:,}", True, SCORE_COLOR)

    def scale(self, song_time_ns):
        # Jumps to full size on a change, then eases back to normal
        if self.bulge_start_ns is None:
            return 1.0
        progress = min(1.0, (song_time_ns - self.bulge_start_ns) / SCORE_BULGE_NS)
        return lerp(SCORE_BULGE_SCALE, 1.0, 1 - (1 - progress) ** 2)

    def draw(self, score, song_time_ns):
        if score != self.score:
            self.set_score(score)
            self.bulge_start_ns = song_time_ns

        panel_rect = self.panel.get_rect(midtop=(WIDTH // 2, round(HEIGHT * 0.02)))
        screen.blit(self.panel, panel_rect)
        screen.blit(self.label, self.label.get_rect(center=(panel_rect.centerx, panel_rect.top + panel_rect.height * 0.2)))

        number = pygame.transform.smoothscale_by(self.number, self.scale(song_time_ns) / SCORE_BULGE_SCALE)
        screen.blit(number, number.get_rect(center=(panel_rect.centerx, panel_rect.top + panel_rect.height * 0.63)))

class ExitNotification:
    # A notification that drops down from the top while the chair faces backwards, telling
    # the player to hold the button to exit. A bar fills up while they hold.

    def __init__(self):
        self.shown = 0.0  # 0.0 = hidden above the screen, 1.0 = fully dropped down
        self.last_time_ns = None
        self.text = render_outlined(EXIT_FONT, EXIT_TEXT, SCORE_COLOR, HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)

    def draw(self, facing_back, hold_fraction, song_time_ns):
        # Slide towards shown or hidden, at the same speed whatever the frame rate
        elapsed_ns = 0 if self.last_time_ns is None else song_time_ns - self.last_time_ns
        self.last_time_ns = song_time_ns
        step = elapsed_ns / EXIT_SLIDE_NS
        self.shown = min(1.0, self.shown + step) if facing_back else max(0.0, self.shown - step)
        if self.shown == 0.0:
            return

        # Ease out, so it slows as it arrives
        eased = 1 - (1 - self.shown) ** 3
        panel = pygame.Rect(0, 0, EXIT_PANEL_SIZE[0], EXIT_PANEL_SIZE[1])
        panel.centerx = WIDTH // 2
        panel.top = round(lerp(-EXIT_PANEL_SIZE[1], HEIGHT * 0.02, eased))

        surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        radius = EXIT_PANEL_SIZE[1] // 5
        pygame.draw.rect(surface, EXIT_PANEL_COLOR, surface.get_rect(), border_radius=radius)
        pygame.draw.rect(surface, EXIT_ACCENT_COLOR, surface.get_rect(), width=3, border_radius=radius)
        screen.blit(surface, panel)
        screen.blit(self.text, self.text.get_rect(center=(panel.centerx, panel.top + panel.height * 0.38)))

        # Hold progress bar
        bar = pygame.Rect(0, 0, round(panel.width * 0.8), max(6, round(panel.height * 0.12)))
        bar.center = (panel.centerx, panel.top + round(panel.height * 0.75))
        pygame.draw.rect(screen, EXIT_BAR_BACK_COLOR, bar, border_radius=bar.height // 2)
        if hold_fraction > 0:
            filled = bar.copy()
            filled.width = max(bar.height, round(bar.width * hold_fraction))
            pygame.draw.rect(screen, EXIT_ACCENT_COLOR, filled, border_radius=bar.height // 2)

# ----------------------------------------
# Constants
# ----------------------------------------

# pygame setup
pygame.init()

# Initialize screen size
# Grab connected HDMI screen's native resolution 
screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
WIDTH, HEIGHT = screen.get_size()
print(f"Screen dimensions: {WIDTH}X{HEIGHT}")

frame_clock = pygame.time.Clock()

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

TOP_Y = HIGHWAY_TOP[0] * HEIGHT
BOTTOM_Y = HIT_LINE_Y * HEIGHT

TOP_LANES_X = lane_centers_x(HIGHWAY_TOP[0])
BOTTOM_LANES_X = lane_centers_x(HIT_LINE_Y)

Z_NEAR = 1.0
Z_FAR = 4.5  # Increase for a steeper camera angle

TRAVEL_TIME_NS = 2_000_000_000  # Time from TOP_Y to BOTTOM_Y
MISS_WINDOW_NS = 150_000_000  # Time past the end of a note before removing it
SONG_END_DELAY_NS = 3_000_000_000  # Time after the last note before the song can end
MAX_PROGRESS = 1 + MISS_WINDOW_NS / TRAVEL_TIME_NS  # Furthest past the hit line anything is drawn

# Note width as a fraction of its lane's width (1.0 = edge to edge). The track narrows with
# distance, so much above this the far side of the outer timing zones crosses the track edge.
NOTE_LANE_FILL = 0.68

# Which note image each lane uses, left to right. Swap filenames here to recolor a lane.
IMAGES_DIR = Path("src") / "graphics" / "assets" / "images"
LANE_NOTE_IMAGES = {
    Lane.A: "red_button.png",
    Lane.B: "orange_button.png",
    Lane.C: "purple_button.png",
    Lane.D: "blue_note.png",
}

MAX_NOTE_WIDTH = round(lane_width_px(HIGHWAY_BOTTOM[0]) * NOTE_LANE_FILL)

# Lane -> its sized base image
note_bases = {lane: load_note_image(filename) for lane, filename in LANE_NOTE_IMAGES.items()}

# Timing zones: the rings on the hit line showing when to press
# Colors match the note images above, so update both when recoloring a lane
LANE_COLORS = {
    Lane.A: (245, 20, 20),
    Lane.B: (255, 125, 0),
    Lane.C: (190, 0, 240),
    Lane.D: (0, 130, 255),
}
HIT_COLOR = (40, 255, 90)
MISS_COLOR = (255, 30, 30)

# The inside of the ring is exactly as wide as a note on the hit line, and as flat as
# the note images, so resizing the notes with NOTE_LANE_FILL resizes the zones too.
ZONE_INNER_WIDTH = lane_width_px(HIT_LINE_Y) * NOTE_LANE_FILL
ZONE_RING_WIDTH = lane_width_px(HIT_LINE_Y) * 0.035
ZONE_ASPECT = max(base.get_height() / base.get_width() for base in note_bases.values())
ZONE_DIM = 0.65         # Brightness of a zone that isn't pressed (1.0 = full lane color)
ZONE_GLOW_SCALE = 1.2  # Halo radius as a multiple of the ring's outer radius
ZONE_SUPERSAMPLE = 3

# Lane -> its timing zone image in each state. The whole ring turns green or red for a hit
# or miss, since a note passing over hides the middle. It turns white when the zone is lit
# in the lane's own color, so a held red lane doesn't look like a miss.
dim_zones = {lane: make_zone_image(dim_color(c), dim_color(c), 60, False) for lane, c in LANE_COLORS.items()}
lit_zones = {lane: make_zone_image((255, 255, 255), c, 110, True) for lane, c in LANE_COLORS.items()}
hit_zones = {lane: make_zone_image(HIT_COLOR, HIT_COLOR, 110, True) for lane in LANE_COLORS}
miss_zones = {lane: make_zone_image(MISS_COLOR, MISS_COLOR, 110, True) for lane in LANE_COLORS}

# Extended note tails
TAIL_LANE_FILL = 0.22     # Width of the path as a fraction of its lane's width
TAIL_ALPHA = 200          # Opacity of the path (0-255)
TAIL_HELD_WHITEN = 0.45   # How much whiter the path gets while the note is held (0.0-1.0)
TAIL_END_FILL = 0.42      # Width of the end marker as a fraction of a note's width
TAIL_SLICES = 12          # Pieces the path is drawn in, for fading towards the top of the track
tail_end_bases = {lane: make_tail_end_image(lane) for lane in LANE_COLORS}

# Lane zones: the panels behind the timing zones showing which lane the chair is pointed at
LANE_ZONE_TOP = 0.845     # Top and bottom of the panels, as fractions of screen height
LANE_ZONE_BOTTOM = 1.0
LANE_ZONE_GAP = 0.05      # Gap between neighboring panels, as a fraction of a lane's width
dim_lane_zones = {lane: make_lane_zone(lane, 28, 70) for lane in LANE_COLORS}
lit_lane_zones = {lane: make_lane_zone(lane, 75, 255) for lane in LANE_COLORS}

# Timing labels: the words shown under a timing zone after a press
HIT_LABELS = {
    HitType.PERFECT: ("Perfect!", (255, 215, 60)),
    HitType.GREAT: ("Great!", (60, 255, 110)),
    HitType.NICE: ("Nice!", (90, 210, 255)),
    HitType.MISS: ("Miss!", (255, 70, 70)),
}
HIT_LABEL_Y = 0.97          # Height of the labels, below the timing zones so they don't cover upcoming notes
HIT_LABEL_POP_SCALE = 1.35  # Size of a label when it first appears
HIT_LABEL_POP_END = 0.25    # Fraction of the animation when it has settled to normal size
HIT_LABEL_FADE_START = 0.6  # Fraction of the animation when it starts fading out
HIT_LABEL_LANES_X = lane_centers_x(HIT_LABEL_Y)
HIT_LABEL_FONT = pygame.font.Font(None, round(HEIGHT * 0.045 * HIT_LABEL_POP_SCALE))
HIT_LABEL_OUTLINE_COLOR = (10, 5, 30)
HIT_LABEL_OUTLINE_PX = max(1, round(HEIGHT * 0.004))
hit_labels = {
    hit_type: render_outlined(HIT_LABEL_FONT, text, color, HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)
    for hit_type, (text, color) in HIT_LABELS.items()
}

# Score display
SCORE_BULGE_SCALE = 1.5         # Size of the number at the peak of the bulge
SCORE_BULGE_NS = 300_000_000    # How long the bulge takes to settle
SCORE_COLOR = (255, 255, 255)
SCORE_LABEL_COLOR = (255, 200, 110)
SCORE_PANEL_COLOR = (10, 5, 30, 190)
SCORE_PANEL_SIZE = (round(HEIGHT * 0.32), round(HEIGHT * 0.13))
SCORE_LABEL_FONT = pygame.font.Font(None, round(HEIGHT * 0.035))
SCORE_FONT = pygame.font.Font(None, round(HEIGHT * 0.085 * SCORE_BULGE_SCALE))

# Exit notification, shown while the chair faces backwards during a song
EXIT_HOLD_NS = 3_000_000_000       # How long to hold the button, facing backwards, to exit
EXIT_SLIDE_NS = 250_000_000        # How long the notification takes to drop down or slide away
EXIT_TEXT = "Hold for 3 seconds to exit"
EXIT_PANEL_SIZE = (round(HEIGHT * 0.55), round(HEIGHT * 0.12))
EXIT_PANEL_COLOR = (14, 8, 38, 250)
EXIT_ACCENT_COLOR = (255, 200, 110)
EXIT_BAR_BACK_COLOR = (60, 50, 85)
EXIT_FONT = pygame.font.Font(None, round(HEIGHT * 0.045))

def play_level(song: StaticSong, song_start_time_ns, game_state: GameState, game_state_lock: threading.Lock) -> str:
    # Plays a song until it ends. Returns how it ended:
    # - "finished": the song played to the end, so the score counts
    # - "back": the player left early (held the button facing backwards, or pressed Esc)
    # - "quit": the window was closed
    displayed_song = DisplayedSong.fromStaticSong(song)
    # The song is over once its last note (including any hold) has passed and the music has stopped
    last_note_end_ns = max((note.timestamp + note.duration for note in song.notes), default=0)
    score_display = ScoreDisplay()
    exit_notification = ExitNotification()
    print(f"Now playing: {song.name}")

    started_song = False
    MP3_DIR = Path(__file__).resolve().parent.parent / "processing" / "mp3s"

    pygame.mixer.init()
    if song.audio_file:
        pygame.mixer.music.load(str(MP3_DIR / song.audio_file))
    else:
        print(f"No audio file set for {song.name}, playing without music")

    while True:
        # poll for events
        # pygame.QUIT event means the user clicked X to close your window
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.mixer.music.stop()
                return "quit"
            # Fullscreen has no close button, so Esc leaves the song
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                pygame.mixer.music.stop()
                return "back"

        song_time_ns = time.monotonic_ns() - song_start_time_ns

        if (song_time_ns > last_note_end_ns + SONG_END_DELAY_NS
                and not pygame.mixer.music.get_busy()):
            return "finished"

        if not started_song and song_time_ns > 0 and song.audio_file:
            pygame.mixer.music.play()
            started_song = True

        # Bring upcoming notes on screen, and remove ones past the miss window
        displayed_song.spawn_notes(song_time_ns, TRAVEL_TIME_NS)
        displayed_song.drop_passed_notes(song_time_ns, MISS_WINDOW_NS)

        screen.blit(bg_image, (0, 0))

        # Copy what this frame needs, so the lock isn't held while drawing
        with game_state_lock:
            lane_states = [replace(lane_state) for lane_state in game_state.lane_states]
            score = game_state.score
            pointed_lane = game_state.hovered_lane
            facing_back = game_state.facing_back
            exit_hold_start_ns = game_state.exit_hold_start_ns
            # Take the newly hit and released notes off the lists, so each is only handled once
            hit_ids = set(game_state.hide_ids)
            game_state.hide_ids.clear()
            release_ids = set(game_state.release_ids)
            game_state.release_ids.clear()

        hide_hit_notes(displayed_song, hit_ids, release_ids)

        # Holding the button while facing backwards for long enough leaves the song
        exit_hold_fraction = 0.0
        if exit_hold_start_ns is not None:
            exit_hold_fraction = min(1.0, (time.monotonic_ns() - exit_hold_start_ns) / EXIT_HOLD_NS)
            if exit_hold_fraction >= 1.0:
                pygame.mixer.music.stop()
                return "back"

        # Light up the lane the chair is pointed at
        draw_lane_zones(pointed_lane)

        # Drawn before the notes so they pass over the zones
        draw_timing_zones(lane_states, song_time_ns)

        # Tails go under all the notes. Far ones first, so nearer ones are drawn on top.
        for displayed_note in reversed(displayed_song.viewable_notes):
            draw_tail(displayed_note, song_time_ns)

        # Draw far notes first so nearer (bigger) notes are drawn on top of them
        for displayed_note in reversed(displayed_song.viewable_notes):
            if displayed_note.display:
                draw_note(displayed_note, song_time_ns)

        draw_hit_labels(lane_states, song_time_ns)
        score_display.draw(score, song_time_ns)
        exit_notification.draw(facing_back, exit_hold_fraction, song_time_ns)

        pygame.display.flip()

        frame_clock.tick(120)
    


