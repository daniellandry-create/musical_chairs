from src.shared.models import StaticNote, StaticSong, DisplayedSong, DisplayedNote, Lane, GameState, HitType
from src.processing.song_processor import ANIMATION_DURATION_NS
import pygame
from dataclasses import replace
import threading
import time
from pathlib import Path
import math
import random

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

def fill_screen(image):
    # Scale an image to cover the whole screen without stretching it, cropping off
    # whatever doesn't fit (evenly from both sides, or top and bottom)
    scale = max(WIDTH / image.get_width(), HEIGHT / image.get_height())
    image = pygame.transform.smoothscale_by(image, scale)
    crop = pygame.Rect(0, 0, WIDTH, HEIGHT)
    crop.center = image.get_rect().center
    return image.subsurface(crop).copy()

def make_track_images():
    # The track, drawn once at startup as two images covering the screen from the top of
    # the track down: the base (dark surface and lane dividers) and the side rails, which
    # go on top of the scrolling fret lines. Drawn at TRACK_SUPERSAMPLE times the size and
    # shrunk, which smooths the edges. The far end fades in, so the track seems to come
    # out of the stage.
    ss = TRACK_SUPERSAMPLE
    top = round(TOP_Y)
    size = (WIDTH * ss, (HEIGHT - top) * ss)

    def point(x_frac, y_frac):
        return x_frac * WIDTH * ss, (y_frac * HEIGHT - top) * ss

    top_y, bottom_y = HIGHWAY_TOP[0], HIGHWAY_BOTTOM[0]
    top_left, top_right = highway_edges(top_y)
    bottom_left, bottom_right = highway_edges(bottom_y)

    base = pygame.Surface(size, pygame.SRCALPHA)
    corners = [point(top_left, top_y), point(top_right, top_y), point(bottom_right, bottom_y), point(bottom_left, bottom_y)]
    pygame.draw.polygon(base, (*TRACK_COLOR, TRACK_ALPHA), corners)
    for i in range(1, NUM_LANES):
        top_x = top_left + (top_right - top_left) * i / NUM_LANES
        bottom_x = bottom_left + (bottom_right - bottom_left) * i / NUM_LANES
        pygame.draw.line(base, TRACK_DIVIDER_COLOR, point(top_x, top_y), point(bottom_x, bottom_y), TRACK_DIVIDER_WIDTH * ss)

    rails = pygame.Surface(size, pygame.SRCALPHA)
    rail_lines = ((point(top_left, top_y), point(bottom_left, bottom_y)), (point(top_right, top_y), point(bottom_right, bottom_y)))
    glow = pygame.Surface(size, pygame.SRCALPHA)
    for start, end in rail_lines:
        pygame.draw.line(glow, (*TRACK_RAIL_GLOW_COLOR, 255), start, end, TRACK_RAIL_WIDTH * ss * 6)
    rails.blit(blur(glow, 12), (0, 0))
    for start, end in rail_lines:
        pygame.draw.line(rails, (*TRACK_RAIL_COLOR, 255), start, end, TRACK_RAIL_WIDTH * ss)

    # Fade in the far end: multiply every pixel's opacity by a ramp from 0 at the top
    # to full TRACK_FADE of the way down
    mask = pygame.Surface(size, pygame.SRCALPHA)
    fade_rows = max(1, TRACK_FADE * size[1])
    for y in range(size[1]):
        pygame.draw.line(mask, (255, 255, 255, round(255 * min(1.0, y / fade_rows))), (0, y), (size[0], y))
    images = []
    for image in (base, rails):
        image.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        images.append(pygame.transform.smoothscale(image, (WIDTH, HEIGHT - top)))
    return images[0], images[1], top

def draw_fret_lines(song_time_ns):
    # Lines across the track every TRACK_FRET_INTERVAL_NS of song time, moving down exactly
    # like notes, so the track looks like it scrolls towards the player
    first = math.floor((song_time_ns - TRAVEL_TIME_NS * (TRACK_BOTTOM_PROGRESS - 1)) / TRACK_FRET_INTERVAL_NS)
    last = math.ceil((song_time_ns + TRAVEL_TIME_NS) / TRACK_FRET_INTERVAL_NS)
    for k in range(first, last + 1):
        t = 1 - (k * TRACK_FRET_INTERVAL_NS - song_time_ns) / TRAVEL_TIME_NS
        # Not yet on the track, or already past the bottom of the screen. (Far past it, the
        # perspective math breaks down, so this check comes first.)
        if t < 0 or t > TRACK_BOTTOM_PROGRESS:
            continue
        p = to_perspective(t)
        y = lerp(TOP_Y, BOTTOM_Y, p)
        if y > HEIGHT:
            continue
        left, right = highway_edges(y / HEIGHT)
        # Fainter and thinner in the distance, fading in with the track: mixed with the
        # color already under the line's middle, since the far end of the track is see-through
        fade = min(1.0, (y - TOP_Y) / ((HEIGHT - TOP_Y) * TRACK_FADE * 1.5))
        under = screen.get_at((round((left + right) / 2 * WIDTH), min(HEIGHT - 1, round(y))))[:3]
        color = lerp_color(under, TRACK_FRET_COLOR, fade)
        pygame.draw.line(screen, color, (left * WIDTH, y), (right * WIDTH, y), max(1, round(lerp(1, 3, p))))

def draw_track(song_time_ns):
    screen.blit(track_base_image, (0, track_top))
    draw_fret_lines(song_time_ns)
    screen.blit(track_rails_image, (0, track_top))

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

def game_font(size):
    # Heavy-metal font used for all text in the game. FONT_SCALE shrinks it a little so
    # text takes about the same width as pygame's default font did at the same size.
    return pygame.font.Font(FONT_PATH, round(size * FONT_SCALE))

def render_outlined(font, text, color, outline_color, outline_px):
    # Render text with an outline, so it stays readable on top of a note of a similar color
    outline = font.render(text, True, outline_color)
    image = pygame.Surface((outline.get_width() + 2 * outline_px, outline.get_height() + 2 * outline_px), pygame.SRCALPHA)
    for step in range(16):
        angle = 2 * math.pi * step / 16
        image.blit(outline, (outline_px + round(outline_px * math.cos(angle)), outline_px + round(outline_px * math.sin(angle))))
    image.blit(font.render(text, True, color), (outline_px, outline_px))
    return image

def lerp_color(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))

def vertical_gradient(size, stops):
    # stops: (fraction of the height, color), top to bottom
    width, height = size
    gradient = pygame.Surface(size, pygame.SRCALPHA)
    for y in range(height):
        f = y / max(1, height - 1)
        for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
            if f0 <= f <= f1:
                pygame.draw.line(gradient, lerp_color(c0, c1, (f - f0) / (f1 - f0)), (0, y), (width, y))
                break
    return gradient

def stacked_text(lines):
    # White text, one line above the other and centered, trimmed to the letters. lines: (text, size)
    images = [game_font(size).render(text, True, (255, 255, 255)) for text, size in lines]
    trims = [image.get_bounding_rect() for image in images]
    text = pygame.Surface((max(r.width for r in trims), sum(r.height for r in trims)), pygame.SRCALPHA)
    y = 0
    for image, trim in zip(images, trims):
        text.blit(image.subsurface(trim), ((text.get_width() - trim.width) // 2, y))
        y += trim.height
    return text

def thicken(text, color, radius, pad):
    # The text's shape in a solid color, grown outward by radius pixels, on a canvas padded by pad
    solid = text.copy()
    solid.fill(color + (255,), special_flags=pygame.BLEND_RGBA_MULT)
    shape = pygame.Surface((text.get_width() + 2 * pad, text.get_height() + 2 * pad), pygame.SRCALPHA)
    steps = max(16, radius * 4)
    for r in range(1, radius + 1):
        for step in range(steps):
            angle = 2 * math.pi * step / steps
            shape.blit(solid, (pad + round(r * math.cos(angle)), pad + round(r * math.sin(angle))))
    shape.blit(solid, (pad, pad))
    return shape

def blur(surface, amount):
    # Cheap blur: shrink, then stretch back to size
    size = surface.get_size()
    small = pygame.transform.smoothscale(surface, (max(1, size[0] // amount), max(1, size[1] // amount)))
    return pygame.transform.smoothscale(small, size)

def render_logo(lines, tilt=None):
    # Fire-gradient letters inside a dark/light/dark outline, with a drop shadow and a soft
    # glow behind, tilted slightly (tilt in degrees counterclockwise; None = LOGO_TILT_DEGREES).
    # Slow to build, so build logos once at startup.
    text = stacked_text(lines)
    u = max(1, round(HEIGHT / 400))  # Outline thickness unit, so the logo looks the same at any resolution
    pad = 14 * u

    logo = pygame.Surface((text.get_width() + 2 * pad, text.get_height() + 2 * pad), pygame.SRCALPHA)
    glow = blur(blur(thicken(text, LOGO_GLOW_COLOR, 6 * u, pad), 10), 4)
    glow.set_alpha(LOGO_GLOW_ALPHA)
    logo.blit(glow, (0, 0))
    shadow = thicken(text, (0, 0, 0), 4 * u, pad)
    shadow.set_alpha(170)
    logo.blit(shadow, (2 * u, 4 * u))
    logo.blit(thicken(text, LOGO_OUTLINE_COLOR, 4 * u, pad), (0, 0))
    logo.blit(thicken(text, LOGO_RING_COLOR, 2 * u + 1, pad), (0, 0))
    logo.blit(thicken(text, LOGO_OUTLINE_COLOR, u, pad), (0, 0))

    fill = vertical_gradient(text.get_size(), LOGO_GRADIENT)
    fill.blit(text, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)  # keep only the letters
    logo.blit(fill, (pad, pad))
    return pygame.transform.rotozoom(logo, LOGO_TILT_DEGREES if tilt is None else tilt, 1)

def pop_and_fade(progress, pop_scale, pop_end, fade_start):
    # For text that pops in large, settles to normal size, then fades out.
    # progress: 0.0-1.0 through the animation. Returns (scale, alpha 0-255).
    scale = lerp(pop_scale, 1.0, min(1.0, progress / pop_end))
    fade = max(0.0, (progress - fade_start) / (1 - fade_start))
    return scale, round(255 * (1 - fade))

def draw_popping(image, pop_scale, progress, center, pop_end=0.25, fade_start=0.6):
    # Draw an image (rendered at its biggest, popped size) partway through popping in and fading out
    scale, alpha = pop_and_fade(progress, pop_scale, pop_end, fade_start)
    image = pygame.transform.smoothscale_by(image, scale / pop_scale)
    image.set_alpha(alpha)
    screen.blit(image, image.get_rect(center=center))

def draw_hit_labels(lane_states, song_time_ns):
    # Under each recently pressed lane's timing zone, show how well timed the press was.
    # Lasts as long as the zone's green/red flash: pops in large, settles, then fades out.
    for lane in LANE_COLORS:
        lane_state = lane_states[lane]
        remaining_ns = lane_state.hit_animation_end_ns - song_time_ns
        if lane_state.hit_type is None or remaining_ns <= 0:
            continue

        progress = min(1.0, max(0.0, 1 - remaining_ns / ANIMATION_DURATION_NS))
        # The labels are rendered at their biggest size, so this only ever shrinks them
        draw_popping(hit_labels[lane_state.hit_type], HIT_LABEL_POP_SCALE, progress,
                     (HIT_LABEL_LANES_X[lane], HIT_LABEL_Y * HEIGHT), HIT_LABEL_POP_END, HIT_LABEL_FADE_START)

def make_spark_images(lane):
    # Glowing dots for one lane's sparks, from brightest and biggest (index 0) to faintest.
    # Drawn with BLEND_ADD, so black is see-through and overlapping sparks glow brighter.
    images = []
    for level in range(SPARK_FADE_STEPS):
        brightness = 1 - level / SPARK_FADE_STEPS
        radius = max(2, round(SPARK_RADIUS * (0.5 + 0.5 * brightness)))
        image = pygame.Surface((2 * radius, 2 * radius))
        for r in range(radius, 0, -1):
            # Lane color at the edge, nearly white at the center, dimmer as the spark fades
            closeness = 1 - r / radius
            color = lerp_color(LANE_COLORS[lane], (255, 255, 230), closeness * 0.8)
            glow = brightness * (0.25 + 0.75 * closeness)
            pygame.draw.circle(image, [round(c * glow) for c in color], (radius, radius), r)
        images.append(image)
    return images

class HitSparks:
    # A burst of sparks from a lane's timing zone each time a note is hit: more for better hits
    def __init__(self):
        self.last_hit_end_ns = [0] * NUM_LANES  # Last hit seen in each lane, to spot new ones
        self.sparks = []  # (x, y, x speed, y speed, start time, lifetime, lane)

    def update(self, lane_states):
        for lane in LANE_COLORS:
            lane_state = lane_states[lane]
            if lane_state.hit_animation_end_ns == self.last_hit_end_ns[lane]:
                continue
            self.last_hit_end_ns[lane] = lane_state.hit_animation_end_ns
            count = SPARK_COUNTS.get(lane_state.hit_type, 0)  # No sparks for a miss
            hit_time_ns = lane_state.hit_animation_end_ns - ANIMATION_DURATION_NS
            for _ in range(count):
                angle = math.radians(-90 + random.uniform(-SPARK_SPREAD_DEGREES, SPARK_SPREAD_DEGREES))
                speed = random.uniform(*SPARK_SPEED)
                self.sparks.append((
                    BOTTOM_LANES_X[lane], BOTTOM_Y,
                    speed * math.cos(angle), speed * math.sin(angle),
                    hit_time_ns, random.uniform(*SPARK_LIFE_NS), lane,
                ))

    def draw(self, song_time_ns):
        alive = []
        for spark in self.sparks:
            x, y, vx, vy, start_ns, life_ns, lane = spark
            age_ns = song_time_ns - start_ns
            if age_ns >= life_ns:
                continue
            alive.append(spark)
            t = max(0, age_ns) / 1e9
            image = spark_images[lane][min(SPARK_FADE_STEPS - 1, int(age_ns / life_ns * SPARK_FADE_STEPS))]
            position = (x + vx * t, y + vy * t + 0.5 * SPARK_GRAVITY * t * t)
            screen.blit(image, image.get_rect(center=position), special_flags=pygame.BLEND_ADD)
        self.sparks = alive

def draw_countdown(song_time_ns):
    # "3", "2", "1" during the lead-in before the song starts, then "Rock!"
    for (start_ns, end_ns), image in zip(COUNTDOWN_TIMES_NS, countdown_images):
        if start_ns <= song_time_ns < end_ns:
            progress = (song_time_ns - start_ns) / (end_ns - start_ns)
            draw_popping(image, CALLOUT_POP_SCALE, progress, (WIDTH // 2, round(HEIGHT * CALLOUT_Y)))

class StreakDisplay:
    # The current streak under the score, and a big callout when it reaches a milestone
    def __init__(self):
        self.streak = 0
        self.image = None
        self.callout = None  # (image, start time) of the milestone being shown
        self.set_streak(0)

    def set_streak(self, streak):
        self.streak = streak
        self.image = render_outlined(STREAK_FONT, f"Streak {streak}", SCORE_LABEL_COLOR, HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)

    def draw(self, streak, song_time_ns, below_y):
        if streak != self.streak:
            for milestone, image in streak_callouts.items():
                if self.streak < milestone <= streak:
                    self.callout = (image, song_time_ns)
            self.set_streak(streak)

        if streak >= STREAK_MIN_SHOWN:
            screen.blit(self.image, self.image.get_rect(midtop=(WIDTH // 2, below_y + round(HEIGHT * 0.008))))

        if self.callout is not None:
            image, start_ns = self.callout
            progress = (song_time_ns - start_ns) / STREAK_CALLOUT_NS
            if progress >= 1:
                self.callout = None
            else:
                draw_popping(image, CALLOUT_POP_SCALE, progress, (WIDTH // 2, round(HEIGHT * CALLOUT_Y)), fade_start=0.7)

def make_progress_bar():
    # The song progress bar at full length: a fire gradient, left to right, with rounded ends
    width, height = PROGRESS_BAR_SIZE
    bar = pygame.Surface((width, height), pygame.SRCALPHA)
    for x in range(width):
        f = x / max(1, width - 1)
        for (f0, c0), (f1, c1) in zip(PROGRESS_GRADIENT, PROGRESS_GRADIENT[1:]):
            if f0 <= f <= f1:
                pygame.draw.line(bar, lerp_color(c0, c1, (f - f0) / (f1 - f0)), (x, 0), (x, height))
                break
    rounded = pygame.Surface((width, height), pygame.SRCALPHA)
    pygame.draw.rect(rounded, (255, 255, 255, 255), rounded.get_rect(), border_radius=height // 2)
    bar.blit(rounded, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return bar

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

    def draw(self, score, song_time_ns, progress):
        # progress: how far through the song, 0.0-1.0, for the bar along the bottom.
        # Returns the bottom of the panel, so things can be drawn under it.
        if score != self.score:
            self.set_score(score)
            self.bulge_start_ns = song_time_ns

        panel_rect = self.panel.get_rect(midtop=(WIDTH // 2, round(HEIGHT * 0.02)))
        screen.blit(self.panel, panel_rect)
        screen.blit(self.label, self.label.get_rect(center=(panel_rect.centerx, panel_rect.top + panel_rect.height * 0.18)))

        number = pygame.transform.smoothscale_by(self.number, self.scale(song_time_ns) / SCORE_BULGE_SCALE)
        screen.blit(number, number.get_rect(center=(panel_rect.centerx, panel_rect.top + panel_rect.height * 0.55)))

        # Song progress bar: the empty track, then the filled part of the fire gradient
        bar = progress_bar.get_rect(midbottom=(panel_rect.centerx, panel_rect.bottom - round(panel_rect.height * 0.08)))
        pygame.draw.rect(screen, PROGRESS_BACK_COLOR, bar, border_radius=bar.height // 2)
        filled = round(bar.width * min(1.0, max(0.0, progress)))
        if filled > 0:
            screen.blit(progress_bar, bar, area=pygame.Rect(0, 0, filled, bar.height))
        return panel_rect.bottom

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
bg_image_path = Path("src") / "graphics" / "assets" / "images" / "background3.png"
bg_image = fill_screen(pygame.image.load(bg_image_path).convert())

# Highway (track) geometry. The track is drawn from these, and notes, timing zones and
# lane panels are all placed with them, so everything lines up with the track.
# Stored as fractions of the screen (0.0-1.0) so it fits any screen size.
HIGHWAY_TOP = (0.400, 0.450, 0.550)     # (y, left edge x, right edge x) where the highway starts
HIGHWAY_BOTTOM = (1.000, 0.158, 0.843)  # (y, left edge x, right edge x) at the bottom of the screen
HIT_LINE_Y = 0.90                       # where notes should be hit, as a fraction of screen height
NUM_LANES = 4

TOP_Y = HIGHWAY_TOP[0] * HEIGHT
BOTTOM_Y = HIT_LINE_Y * HEIGHT

TOP_LANES_X = lane_centers_x(HIGHWAY_TOP[0])
BOTTOM_LANES_X = lane_centers_x(HIT_LINE_Y)

# Depth of the far end of the track, relative to the hit line (Z_NEAR). Worked out from the
# track's shape: something twice as far away looks half as wide, so the track's width at the
# hit line divided by its width at the top is how many times farther away the top is.
# This keeps evenly timed notes evenly spaced along the track, however the track is shaped.
Z_NEAR = 1.0
Z_FAR = Z_NEAR * (lambda left, right: right - left)(*highway_edges(HIT_LINE_Y)) / (HIGHWAY_TOP[2] - HIGHWAY_TOP[1])

# How fast notes move as they reach the hit line, in screen heights per second. This is what
# sets how hard a song feels; the time a note spends on the track follows from it, so a
# longer track shows notes earlier without making them faster at the hit line.
HIT_LINE_SPEED = 0.675
# Time from TOP_Y to BOTTOM_Y. At the hit line, a note moves Z_FAR times faster than the
# average speed (BOTTOM_Y - TOP_Y) / TRAVEL_TIME, because of perspective.
TRAVEL_TIME_NS = round((BOTTOM_Y - TOP_Y) / HEIGHT * Z_FAR / HIT_LINE_SPEED * 1e9)
MISS_WINDOW_NS = 150_000_000  # Time past the end of a note before removing it
SONG_END_DELAY_NS = 3_000_000_000  # Time after the last note before the song can end
MAX_PROGRESS = 1 + MISS_WINDOW_NS / TRAVEL_TIME_NS  # Furthest past the hit line anything is drawn

# The track the notes travel down, drawn over the background (see make_track_images)
TRACK_COLOR = (12, 8, 26)               # Surface color
TRACK_ALPHA = 230                       # Surface opacity (0-255): the crowd shows through a little
TRACK_FADE = 0.3                        # Fraction of the track's height, from the far end, that fades in
TRACK_DIVIDER_COLOR = (255, 255, 255, 40)  # Lines between lanes
TRACK_DIVIDER_WIDTH = max(1, round(HEIGHT * 0.0015))
TRACK_RAIL_COLOR = (255, 225, 180)      # Glowing edges: bright core...
TRACK_RAIL_GLOW_COLOR = (255, 120, 30)  # ...inside an orange glow, matching the stage lights
TRACK_RAIL_WIDTH = max(2, round(HEIGHT * 0.003))
TRACK_FRET_COLOR = (95, 80, 135)        # Lines across the track that scroll with the notes
TRACK_FRET_INTERVAL_NS = 500_000_000    # Song time between fret lines
TRACK_SUPERSAMPLE = 2
# Linear progress (see track_progress) at the bottom of the screen, so fret lines are drawn all the way down
TRACK_BOTTOM_PROGRESS = next(t / 100 for t in range(100, 400) if lerp(TOP_Y, BOTTOM_Y, to_perspective(t / 100)) >= HEIGHT)
track_base_image, track_rails_image, track_top = make_track_images()

# Note width as a fraction of its lane's width (1.0 = edge to edge). The track narrows with
# distance, so much above this the far side of the outer timing zones crosses the track edge.
NOTE_LANE_FILL = 0.68

# Which note image each lane uses, left to right. Swap filenames here to recolor a lane.
IMAGES_DIR = Path("src") / "graphics" / "assets" / "images"

# Font for all text (Metal Mania, SIL Open Font License: see assets/fonts/OFL.txt)
FONT_PATH = Path("src") / "graphics" / "assets" / "fonts" / "MetalMania-Regular.ttf"
FONT_SCALE = 0.9

# Logo-style text (title, headings, countdown, callouts): see render_logo
LOGO_GRADIENT = (  # Letter fill, top to bottom
    (0.0, (255, 252, 215)),
    (0.35, (255, 215, 70)),
    (0.65, (255, 120, 20)),
    (1.0, (205, 25, 45)),
)
LOGO_OUTLINE_COLOR = (25, 5, 20)
LOGO_RING_COLOR = (255, 235, 245)  # Light ring between the dark outlines
LOGO_GLOW_COLOR = (255, 60, 200)
LOGO_GLOW_ALPHA = 150
LOGO_TILT_DEGREES = 3              # Counterclockwise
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
HIT_LABEL_FONT = game_font(round(HEIGHT * 0.045 * HIT_LABEL_POP_SCALE))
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
SCORE_PANEL_SIZE = (round(HEIGHT * 0.32), round(HEIGHT * 0.15))
SCORE_LABEL_FONT = game_font(round(HEIGHT * 0.035))
SCORE_FONT = game_font(round(HEIGHT * 0.085 * SCORE_BULGE_SCALE))

# Exit notification, shown while the chair faces backwards during a song
EXIT_HOLD_NS = 3_000_000_000       # How long to hold the button, facing backwards, to exit
EXIT_SLIDE_NS = 250_000_000        # How long the notification takes to drop down or slide away
EXIT_TEXT = "Hold for 3 seconds to exit"
EXIT_PANEL_SIZE = (round(HEIGHT * 0.55), round(HEIGHT * 0.12))
EXIT_PANEL_COLOR = (14, 8, 38, 250)
EXIT_ACCENT_COLOR = (255, 200, 110)
EXIT_BAR_BACK_COLOR = (60, 50, 85)
EXIT_FONT = game_font(round(HEIGHT * 0.045))

# Song progress bar, along the bottom of the score panel
PROGRESS_BAR_SIZE = (round(SCORE_PANEL_SIZE[0] * 0.8), max(4, round(HEIGHT * 0.007)))
PROGRESS_GRADIENT = ((0.0, (255, 215, 70)), (0.5, (255, 120, 20)), (1.0, (230, 30, 50)))  # Left to right
PROGRESS_BACK_COLOR = (60, 50, 85)
progress_bar = make_progress_bar()

# Sparks that fly up from a timing zone when a note is hit
SPARK_COUNTS = {HitType.PERFECT: 28, HitType.GREAT: 18, HitType.NICE: 10}  # Sparks per hit
SPARK_LIFE_NS = (400_000_000, 700_000_000)    # Each spark lives a random time in this range
SPARK_SPEED = (HEIGHT * 0.35, HEIGHT * 0.9)  # Starting speed range, in pixels per second
SPARK_SPREAD_DEGREES = 55                     # Furthest a spark flies from straight up
SPARK_GRAVITY = HEIGHT * 1.6                  # Pixels per second per second
SPARK_RADIUS = max(4, round(HEIGHT * 0.013))
SPARK_FADE_STEPS = 8
spark_images = {lane: make_spark_images(lane) for lane in LANE_COLORS}

# Big logo-style callouts in the middle of the screen: the countdown and streak milestones
CALLOUT_Y = 0.29          # Height of their centers, above the far end of the highway
CALLOUT_POP_SCALE = 1.3   # Size when they first appear (rendered at this size)
COUNTDOWN_TIMES_NS = (    # (start, end) song times of "3", "2", "1" and "Rock!"
    (-3_000_000_000, -2_000_000_000),
    (-2_000_000_000, -1_000_000_000),
    (-1_000_000_000, 0),
    (0, 800_000_000),
)
countdown_images = [
    render_logo([(text, round(HEIGHT * size * CALLOUT_POP_SCALE))])
    for text, size in (("3", 0.2), ("2", 0.2), ("1", 0.2), ("Rock!", 0.17))
]

# Streak: shown under the score, with a callout at each milestone
STREAK_MIN_SHOWN = 2               # Hide the streak below this
STREAK_FONT = game_font(round(HEIGHT * 0.04))
STREAK_CALLOUT_NS = 1_300_000_000  # How long a milestone callout lasts
streak_callouts = {
    milestone: render_logo([(f"{milestone} Note Streak!", round(HEIGHT * 0.075 * CALLOUT_POP_SCALE))])
    for milestone in (10, 25, 50, 100)
}

def play_level(song: StaticSong, song_start_time_ns, game_state: GameState, game_state_lock: threading.Lock) -> str:
    # Plays a song until it ends. Returns how it ended:
    # - "finished": the song played to the end, so the score counts
    # - "back": the player left early (held the button facing backwards, or pressed Esc)
    # - "quit": the window was closed
    displayed_song = DisplayedSong.fromStaticSong(song)
    # The song is over once its last note (including any hold) has passed and the music has stopped
    last_note_end_ns = max((note.timestamp + note.duration for note in song.notes), default=0)
    score_display = ScoreDisplay()
    streak_display = StreakDisplay()
    hit_sparks = HitSparks()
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
            streak = game_state.streak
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
        draw_track(song_time_ns)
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

        # Sparks from each new hit, over the notes
        hit_sparks.update(lane_states)
        hit_sparks.draw(song_time_ns)

        draw_hit_labels(lane_states, song_time_ns)
        progress = song_time_ns / last_note_end_ns if last_note_end_ns > 0 else 0.0
        score_bottom = score_display.draw(score, song_time_ns, progress)
        streak_display.draw(streak, song_time_ns, score_bottom)
        draw_countdown(song_time_ns)
        exit_notification.draw(facing_back, exit_hold_fraction, song_time_ns)

        pygame.display.flip()

        frame_clock.tick(120)
    


