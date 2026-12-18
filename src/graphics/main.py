from src.shared.models import StaticNote, StaticSong, DisplayedSong, DisplayedNote, Lane, GameState, HitType, PLAYER_1, PLAYER_2, PLAYER_NAMES, PLAYER_LANE_COUNTS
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

def lerp(a, b, t):
    return a + (b - a) * t

def fill_screen(image):
    # Scale an image to cover the whole screen without stretching it, cropping off
    # whatever doesn't fit (evenly from both sides, or top and bottom)
    scale = max(WIDTH / image.get_width(), HEIGHT / image.get_height())
    image = pygame.transform.smoothscale_by(image, scale)
    crop = pygame.Rect(0, 0, WIDTH, HEIGHT)
    crop.center = image.get_rect().center
    return image.subsurface(crop).copy()

def load_note_image(filename):
    # A note image with its empty margins trimmed, at its original size. Each track sizes
    # its own copies (see Track).
    image = pygame.image.load(IMAGES_DIR / filename).convert_alpha()
    return image.subsurface(image.get_bounding_rect(min_alpha=10)).copy()

def tinted_note_image(filename, color):
    # A note image recolored: made gray (brightened, since the colors darken when grayed),
    # then multiplied by color. Used for the drum notes, which have no images of their own.
    image = pygame.transform.grayscale(load_note_image(filename))
    image.blit(image.copy(), (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    image.fill((*color, 255), special_flags=pygame.BLEND_RGBA_MULT)
    return image

def dim_color(color):
    return tuple(round(c * ZONE_DIM) for c in color)

# ----------------------------------------
# Tracks
# ----------------------------------------

class Track:
    # One player's track: its shape on screen, and everything drawn on it (the track itself,
    # lane panels, timing zones, notes, tails, sparks and timing labels). Notes, zones and
    # panels are all placed from the track's shape, so everything lines up with the track.
    #
    # top, bottom: (y, left edge x, right edge x) where the track starts (its far end) and at
    #   the bottom of the screen, as fractions of the screen (0.0-1.0) so it fits any screen size
    # lane_colors: each lane's color, left to right (the number of lanes follows from it)
    # note_images: each lane's note image (as from load_note_image), left to right
    # note_fill: note width as a fraction of its lane's width (1.0 = edge to edge). The track
    #   narrows with distance, so much above 0.68 the far side of the outer timing zones
    #   crosses the track edge.
    # Slow to build (it draws its images), so tracks are built once at startup.

    def __init__(self, top, bottom, lane_colors, note_images, note_fill):
        self.top = top
        self.bottom = bottom
        self.lane_colors = lane_colors
        self.num_lanes = len(lane_colors)
        self.note_fill = note_fill

        self.top_y = top[0] * HEIGHT
        self.hit_y = HIT_LINE_Y * HEIGHT  # Where notes should be hit
        self.top_lanes_x = self.lane_centers_x(top[0])
        self.hit_lanes_x = self.lane_centers_x(HIT_LINE_Y)
        self.label_lanes_x = self.lane_centers_x(HIT_LABEL_Y)

        # Depth of the far end of the track, relative to the hit line (Z_NEAR). Worked out from
        # the track's shape: something twice as far away looks half as wide, so the track's width
        # at the hit line divided by its width at the top is how many times farther away the top
        # is. This keeps evenly timed notes evenly spaced along the track, however it's shaped.
        hit_left, hit_right = self.edges(HIT_LINE_Y)
        self.z_far = Z_NEAR * (hit_right - hit_left) / (top[2] - top[1])

        # Time a note takes from the top of the track to the hit line. At the hit line, a note
        # moves z_far times faster than the average speed (hit_y - top_y) / travel time, because
        # of perspective, so this keeps notes moving at HIT_LINE_SPEED as they reach it.
        self.travel_time_ns = round((self.hit_y - self.top_y) / HEIGHT * self.z_far / HIT_LINE_SPEED * 1e9)
        self.max_progress = 1 + MISS_WINDOW_NS / self.travel_time_ns  # Furthest past the hit line anything is drawn
        # Linear progress (see progress) at the bottom of the screen, so fret lines are drawn all the way down
        self.bottom_progress = next(t / 100 for t in range(100, 400) if lerp(self.top_y, self.hit_y, self.to_perspective(t / 100)) >= HEIGHT)

        # Notes: each lane's image at the widest a note can get (the bottom of the screen), so
        # per-frame scaling only ever shrinks it, which keeps it sharp. Every frame scales a
        # fresh copy of this base, so resampling errors never build up.
        self.max_note_width = round(self.lane_width_px(bottom[0]) * note_fill)
        self.note_bases = [
            pygame.transform.smoothscale(image, (self.max_note_width, round(self.max_note_width * image.get_height() / image.get_width())))
            for image in note_images
        ]

        # Timing zones: the rings on the hit line showing when to press. The inside of the ring
        # is exactly as wide as a note on the hit line, and as flat as the note images.
        self.zone_inner_width = self.lane_width_px(HIT_LINE_Y) * note_fill
        self.zone_ring_width = self.zone_inner_width * ZONE_RING_FRACTION
        self.zone_aspect = max(base.get_height() / base.get_width() for base in self.note_bases)
        # Each lane's timing zone image in each state. The whole ring turns green or red for a
        # hit or miss, since a note passing over hides the middle. It turns white when the zone
        # is lit in the lane's own color, so a held red lane doesn't look like a miss.
        self.dim_zones = [self.make_zone_image(dim_color(c), dim_color(c), 60, False) for c in lane_colors]
        self.lit_zones = [self.make_zone_image((255, 255, 255), c, 110, True) for c in lane_colors]
        self.hit_zone = self.make_zone_image(HIT_COLOR, HIT_COLOR, 110, True)
        self.miss_zone = self.make_zone_image(MISS_COLOR, MISS_COLOR, 110, True)

        self.tail_end_bases = [self.make_tail_end_image(lane) for lane in range(self.num_lanes)]

        # Lane panels behind the timing zones, lit for the lane being played
        self.dim_lane_panels = [self.make_lane_panel(lane, 28, 70) for lane in range(self.num_lanes)]
        self.lit_lane_panels = [self.make_lane_panel(lane, 75, 255) for lane in range(self.num_lanes)]

        self.spark_images = [make_spark_images(color) for color in lane_colors]

        # Timing labels, shrunk to fit lanes narrower than HIT_LABEL_FULL_SIZE_LANE
        label_scale = min(1.0, self.lane_width_px(HIT_LABEL_Y) / (HIT_LABEL_FULL_SIZE_LANE * HEIGHT))
        self.hit_labels = {hit_type: pygame.transform.smoothscale_by(image, label_scale) for hit_type, image in hit_labels.items()}

        self.base_image, self.rails_image, self.image_position = self.make_track_images()

    # ---- Shape ----

    def edges(self, y_frac):
        # Left and right track edges at height y_frac, as fractions of screen width
        top_y, top_left, top_right = self.top
        bottom_y, bottom_left, bottom_right = self.bottom
        t = (y_frac - top_y) / (bottom_y - top_y)
        return lerp(top_left, bottom_left, t), lerp(top_right, bottom_right, t)

    def lane_width_px(self, y_frac):
        # Width in pixels of one lane at height y_frac
        left, right = self.edges(y_frac)
        return (right - left) / self.num_lanes * WIDTH

    def lane_centers_x(self, y_frac):
        # Pixel x of the center of each lane at height y_frac (a fraction of screen height)
        left, _ = self.edges(y_frac)
        lane_width = self.lane_width_px(y_frac)
        return [left * WIDTH + lane_width * (i + 0.5) for i in range(self.num_lanes)]

    def to_perspective(self, t):
        # Converts linear progress t (0.0 -> 1.0) into 3D perspective progress (0.0 -> 1.0)
        z = self.z_far - t * (self.z_far - Z_NEAR)
        inv_z = 1.0 / z
        inv_far = 1.0 / self.z_far
        inv_near = 1.0 / Z_NEAR
        return (inv_z - inv_far) / (inv_near - inv_far)

    def progress(self, timestamp, song_time_ns):
        # Linear progress of something due at timestamp: 0.0 at the top, 1.0 at the hit line,
        # slightly above 1.0 while inside the miss window
        return max(0.0, 1 - (timestamp - song_time_ns) / self.travel_time_ns)

    def position(self, lane, t):
        # Screen position of a point in a lane at linear progress t.
        # One perspective value drives position, and size follows from position.
        p = self.to_perspective(t)
        return lerp(self.top_lanes_x[lane], self.hit_lanes_x[lane], p), lerp(self.top_y, self.hit_y, p)

    # ---- The track itself ----

    def make_track_images(self):
        # The track, drawn once as two images covering it from its top down: the base (dark
        # surface and lane dividers) and the side rails, which go on top of the scrolling fret
        # lines. Drawn at TRACK_SUPERSAMPLE times the size and shrunk, which smooths the edges.
        # The far end fades in, so the track seems to come out of the stage.
        # Returns the two images and where their top left corner goes.
        ss = TRACK_SUPERSAMPLE
        top_y, bottom_y = self.top[0], self.bottom[0]
        top_left, top_right = self.edges(top_y)
        bottom_left, bottom_right = self.edges(bottom_y)

        # Just big enough for the track and the glow around its rails
        margin = TRACK_RAIL_WIDTH * 8
        left = max(0, math.floor(min(top_left, bottom_left) * WIDTH) - margin)
        right = min(WIDTH, math.ceil(max(top_right, bottom_right) * WIDTH) + margin)
        top = round(self.top_y)
        size = ((right - left) * ss, (HEIGHT - top) * ss)

        def point(x_frac, y_frac):
            return (x_frac * WIDTH - left) * ss, (y_frac * HEIGHT - top) * ss

        base = pygame.Surface(size, pygame.SRCALPHA)
        corners = [point(top_left, top_y), point(top_right, top_y), point(bottom_right, bottom_y), point(bottom_left, bottom_y)]
        pygame.draw.polygon(base, (*TRACK_COLOR, TRACK_ALPHA), corners)
        for i in range(1, self.num_lanes):
            top_x = top_left + (top_right - top_left) * i / self.num_lanes
            bottom_x = bottom_left + (bottom_right - bottom_left) * i / self.num_lanes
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
            images.append(pygame.transform.smoothscale(image, (right - left, HEIGHT - top)))
        return images[0], images[1], (left, top)

    def draw_fret_lines(self, song_time_ns):
        # Lines across the track every TRACK_FRET_INTERVAL_NS of song time, moving down exactly
        # like notes, so the track looks like it scrolls towards the player
        first = math.floor((song_time_ns - self.travel_time_ns * (self.bottom_progress - 1)) / TRACK_FRET_INTERVAL_NS)
        last = math.ceil((song_time_ns + self.travel_time_ns) / TRACK_FRET_INTERVAL_NS)
        for k in range(first, last + 1):
            t = 1 - (k * TRACK_FRET_INTERVAL_NS - song_time_ns) / self.travel_time_ns
            # Not yet on the track, or already past the bottom of the screen. (Far past it, the
            # perspective math breaks down, so this check comes first.)
            if t < 0 or t > self.bottom_progress:
                continue
            p = self.to_perspective(t)
            y = lerp(self.top_y, self.hit_y, p)
            if y > HEIGHT:
                continue
            left, right = self.edges(y / HEIGHT)
            # Fainter and thinner in the distance, fading in with the track: mixed with the
            # color already under the line's middle, since the far end of the track is see-through
            fade = min(1.0, (y - self.top_y) / ((HEIGHT - self.top_y) * TRACK_FADE * 1.5))
            under = screen.get_at((round((left + right) / 2 * WIDTH), min(HEIGHT - 1, round(y))))[:3]
            color = lerp_color(under, TRACK_FRET_COLOR, fade)
            pygame.draw.line(screen, color, (left * WIDTH, y), (right * WIDTH, y), max(1, round(lerp(1, 3, p))))

    def draw_surface(self, song_time_ns):
        # The track, with its fret lines between the surface and the rails
        screen.blit(self.base_image, self.image_position)
        self.draw_fret_lines(song_time_ns)
        screen.blit(self.rails_image, self.image_position)

    # ---- Lane panels ----

    def make_lane_panel(self, lane, fill_alpha, outline_alpha):
        # Build a panel lying on the track behind a timing zone, as wide as the lane and
        # narrowing with the track. Returns the image and where its top left corner goes.
        # Drawn at ZONE_SUPERSAMPLE times the size and shrunk, which smooths the edges.
        corners = []
        for y_frac, sides in ((LANE_ZONE_TOP, (0, 1)), (LANE_ZONE_BOTTOM, (1, 0))):
            lane_width = self.lane_width_px(y_frac)
            for side in sides:
                # Pull each side in slightly to leave a gap between neighboring lanes
                inset = LANE_ZONE_GAP / 2 * (1 - 2 * side)
                corners.append((self.lane_centers_x(y_frac)[lane] + (side - 0.5 + inset) * lane_width, y_frac * HEIGHT))

        margin = 4  # room for the outline, which is centered on the panel's edge
        left = math.floor(min(x for x, _ in corners)) - margin
        top = math.floor(min(y for _, y in corners)) - margin
        width = math.ceil(max(x for x, _ in corners)) + margin - left
        height = math.ceil(max(y for _, y in corners)) + margin - top

        color = self.lane_colors[lane]
        image = pygame.Surface((width * ZONE_SUPERSAMPLE, height * ZONE_SUPERSAMPLE), pygame.SRCALPHA)
        points = [((x - left) * ZONE_SUPERSAMPLE, (y - top) * ZONE_SUPERSAMPLE) for x, y in corners]
        pygame.draw.polygon(image, (*color, fill_alpha), points)
        pygame.draw.polygon(image, (*color, outline_alpha), points, width=2 * ZONE_SUPERSAMPLE)
        return pygame.transform.smoothscale(image, (width, height)), (left, top)

    def draw_lane_panels(self, lit_lanes):
        # Light up the given lanes' panels: the lane the chair points at, or the drum pads held
        for lane in range(self.num_lanes):
            image, position = self.lit_lane_panels[lane] if lane in lit_lanes else self.dim_lane_panels[lane]
            screen.blit(image, position)

    # ---- Timing zones ----

    def make_zone_image(self, ring_color, fill_color, fill_alpha, glow):
        # Build a timing zone: a ring lying flat on the track that a note fits exactly inside,
        # with a soft halo of fill_color around it if glow is set.
        # Drawn as a circle at ZONE_SUPERSAMPLE times the size, then shrunk (which smooths the
        # edges) and flattened to match the angle the notes are seen from.
        inner_radius = round(self.zone_inner_width / 2 * ZONE_SUPERSAMPLE)
        ring_width = max(1, round(self.zone_ring_width * ZONE_SUPERSAMPLE))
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
        return pygame.transform.smoothscale(image, (round(width), round(width * self.zone_aspect)))

    def zone_image(self, lane, lane_state, song_time_ns):
        # Pick how a lane's timing zone looks right now
        if lane_state.hit_type is not None and song_time_ns < lane_state.hit_animation_end_ns:
            # Just pressed: show if it was a hit or a miss
            return self.miss_zone if lane_state.hit_type == HitType.MISS else self.hit_zone
        if lane_state.pressed:
            return self.lit_zones[lane]
        return self.dim_zones[lane]

    def draw_timing_zones(self, lane_states, song_time_ns):
        for lane in range(self.num_lanes):
            image = self.zone_image(lane, lane_states[lane], song_time_ns)
            screen.blit(image, image.get_rect(center=(self.hit_lanes_x[lane], self.hit_y)))

    # ---- Notes ----

    def draw_note(self, displayed_note, song_time_ns):
        note = displayed_note.static_note
        t = self.progress(note.timestamp, song_time_ns)
        # A missed extended note stays on the track until its tail ends, but its head goes
        # off like any other note once past the miss window
        if t > self.max_progress:
            return
        lane = note.lane.value
        x, y = self.position(lane, t)

        # Pick this lane's color, then size it to the lane width at its current height,
        # keeping the image's aspect ratio
        base = self.note_bases[lane]
        note_w = max(1, round(self.lane_width_px(y / HEIGHT) * self.note_fill))
        note_h = max(1, round(note_w * base.get_height() / base.get_width()))
        img = pygame.transform.smoothscale(base, (note_w, note_h))
        img.set_alpha(t*255)
        screen.blit(img, img.get_rect(center=(x, y)))  # centered on the lane, not top-left

    def make_tail_end_image(self, lane):
        # Build the marker at the end of an extended note's tail: a flat disc in the lane's
        # color with a white rim, at the widest it can get (like the note images)
        width = round(self.max_note_width * TAIL_END_FILL)
        radius = width * ZONE_SUPERSAMPLE // 2
        image = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
        pygame.draw.circle(image, self.lane_colors[lane], (radius, radius), radius)
        pygame.draw.circle(image, (255, 255, 255), (radius, radius), radius, width=max(1, round(radius * 0.16)))
        return pygame.transform.smoothscale(image, (width, round(width * self.zone_aspect)))

    def draw_tail(self, displayed_note, song_time_ns):
        # Draw an extended note's tail: a path down the middle of its lane from the note to
        # a marker showing when to release. While the note is held (its head was hit),
        # the tail starts at the hit line, so it looks like it's being used up.
        note = displayed_note.static_note
        if note.duration <= 0 or not displayed_note.tail_display:
            return

        held = not displayed_note.display
        # If the head was missed, the tail stops at the end of the miss window and runs out there
        t_start = 1.0 if held else min(self.max_progress, self.progress(note.timestamp, song_time_ns))
        t_end = self.progress(note.timestamp + note.duration, song_time_ns)
        lane = note.lane.value
        lane_color = self.lane_colors[lane]
        color = tuple(round(lerp(c, 255, TAIL_HELD_WHITEN)) for c in lane_color) if held else lane_color

        if t_end < t_start:
            # The path is drawn as slices, each faded like a note at that point on the track
            edges = []  # (y, left x, right x, alpha) down the tail
            for i in range(TAIL_SLICES + 1):
                t = lerp(t_end, t_start, i / TAIL_SLICES)
                x, y = self.position(lane, t)
                half_width = self.lane_width_px(y / HEIGHT) * self.note_fill * TAIL_NOTE_FILL / 2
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
        x, y = self.position(lane, t_end)
        base = self.tail_end_bases[lane]
        marker_w = max(1, round(self.lane_width_px(y / HEIGHT) * self.note_fill * TAIL_END_FILL))
        marker = pygame.transform.smoothscale(base, (marker_w, max(1, round(marker_w * base.get_height() / base.get_width()))))
        marker.set_alpha(min(1.0, t_end) * 255)
        screen.blit(marker, marker.get_rect(center=(x, y)))

    def draw_notes(self, displayed_song, song_time_ns):
        # Tails go under all the notes. Far ones first, so nearer ones are drawn on top.
        for displayed_note in reversed(displayed_song.viewable_notes):
            self.draw_tail(displayed_note, song_time_ns)

        # Draw far notes first so nearer (bigger) notes are drawn on top of them
        for displayed_note in reversed(displayed_song.viewable_notes):
            if displayed_note.display:
                self.draw_note(displayed_note, song_time_ns)

    # ---- Timing labels ----

    def draw_hit_labels(self, lane_states, song_time_ns):
        # Under each recently pressed lane's timing zone, show how well timed the press was.
        # Lasts as long as the zone's green/red flash: pops in large, settles, then fades out.
        for lane in range(self.num_lanes):
            lane_state = lane_states[lane]
            remaining_ns = lane_state.hit_animation_end_ns - song_time_ns
            if lane_state.hit_type is None or remaining_ns <= 0:
                continue

            progress = min(1.0, max(0.0, 1 - remaining_ns / ANIMATION_DURATION_NS))
            # The labels are rendered at their biggest size, so this only ever shrinks them
            draw_popping(self.hit_labels[lane_state.hit_type], HIT_LABEL_POP_SCALE, progress,
                         (self.label_lanes_x[lane], HIT_LABEL_Y * HEIGHT), HIT_LABEL_POP_END, HIT_LABEL_FADE_START)

def side_by_side(top_y, bottom_y, lane_width_top, lane_width_bottom, lane_counts, gap_lanes):
    # Shapes (top, bottom) of tracks laid side by side, left to right, as one road centered on
    # the screen: every lane is the same width at every height, so notes are the same size on
    # every track, and the tracks are gap_lanes lane widths apart. lane_counts is how many lanes
    # each track has. Widths are fractions of the screen width, at the top and bottom of the road.
    total_lanes = sum(lane_counts) + gap_lanes * (len(lane_counts) - 1)
    shapes = []
    start = 0  # Left edge of the next track, in lane widths from the road's left edge
    for count in lane_counts:
        def edge(y, lane_width):
            left = 0.5 + (start - total_lanes / 2) * lane_width
            return (y, left, left + count * lane_width)
        shapes.append((edge(top_y, lane_width_top), edge(bottom_y, lane_width_bottom)))
        start += count + gap_lanes
    return shapes

# ----------------------------------------
# Text
# ----------------------------------------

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

# ----------------------------------------
# Effects and HUD
# ----------------------------------------

def make_spark_images(lane_color):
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
            color = lerp_color(lane_color, (255, 255, 230), closeness * 0.8)
            glow = brightness * (0.25 + 0.75 * closeness)
            pygame.draw.circle(image, [round(c * glow) for c in color], (radius, radius), r)
        images.append(image)
    return images

class HitSparks:
    # A burst of sparks from a lane's timing zone each time a note is hit: more for better hits
    def __init__(self, track: Track):
        self.track = track
        self.last_hit_end_ns = [0] * track.num_lanes  # Last hit seen in each lane, to spot new ones
        self.sparks = []  # (x, y, x speed, y speed, start time, lifetime, lane)

    def update(self, lane_states):
        for lane in range(self.track.num_lanes):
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
                    self.track.hit_lanes_x[lane], self.track.hit_y,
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
            image = self.track.spark_images[lane][min(SPARK_FADE_STEPS - 1, int(age_ns / life_ns * SPARK_FADE_STEPS))]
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
    # A player's current streak, and a big callout when it reaches a milestone.
    # callout_center: where the callouts pop up. callout_scale shrinks them (1.0 = full size).
    def __init__(self, callout_center, callout_scale=1.0):
        self.streak = 0
        self.image = None
        self.callout = None  # (image, start time) of the milestone being shown
        self.callout_center = callout_center
        self.callouts = {
            milestone: image if callout_scale == 1.0 else pygame.transform.smoothscale_by(image, callout_scale)
            for milestone, image in streak_callouts.items()
        }
        self.set_streak(0)

    def set_streak(self, streak):
        self.streak = streak
        self.image = render_outlined(STREAK_FONT, f"Streak {streak}", SCORE_LABEL_COLOR, HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)

    def draw(self, streak, song_time_ns, label_midtop):
        # label_midtop: where the "Streak 12" line goes (its top middle)
        if streak != self.streak:
            for milestone, image in self.callouts.items():
                if self.streak < milestone <= streak:
                    self.callout = (image, song_time_ns)
            self.set_streak(streak)

        if streak >= STREAK_MIN_SHOWN:
            screen.blit(self.image, self.image.get_rect(midtop=label_midtop))

        if self.callout is not None:
            image, start_ns = self.callout
            progress = (song_time_ns - start_ns) / STREAK_CALLOUT_NS
            if progress >= 1:
                self.callout = None
            else:
                draw_popping(image, CALLOUT_POP_SCALE, progress, self.callout_center, fade_start=0.7)

class PlayerPanel:
    # In 2-player songs: a panel beside each player's track with their part's name, their own
    # score and their streak (the score at the top is the team's)
    def __init__(self, player, center):
        self.center = center
        self.panel = pygame.Surface(PLAYER_PANEL_SIZE, pygame.SRCALPHA)
        rect = self.panel.get_rect()
        pygame.draw.rect(self.panel, SCORE_PANEL_COLOR, rect, border_radius=rect.height // 6)
        pygame.draw.rect(self.panel, (*PLAYER_COLORS[player], 255), rect, width=3, border_radius=rect.height // 6)
        name = render_outlined(PLAYER_NAME_FONT, PLAYER_NAMES[player].upper(), PLAYER_COLORS[player], HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)
        self.panel.blit(name, name.get_rect(center=(rect.centerx, rect.height * 0.2)))
        self.score = None
        self.number = None
        # Milestone callouts pop up a little below the panel, beside the track
        self.streak_display = StreakDisplay((center[0], center[1] + PLAYER_PANEL_SIZE[1] * 1.6), PLAYER_CALLOUT_SCALE)

    def draw(self, score, streak, song_time_ns):
        if score != self.score:
            self.score = score
            self.number = PLAYER_SCORE_FONT.render(f"{score:,}", True, SCORE_COLOR)
        rect = self.panel.get_rect(center=self.center)
        screen.blit(self.panel, rect)
        screen.blit(self.number, self.number.get_rect(center=(rect.centerx, rect.top + rect.height * 0.5)))
        self.streak_display.draw(streak, song_time_ns, (rect.centerx, rect.top + rect.height * 0.68))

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
    # Draws the score at the top of the screen, bulging whenever it changes.
    # label: the heading over the number ("TEAM SCORE" in 2-player songs)
    def __init__(self, label="SCORE"):
        self.label = SCORE_LABEL_FONT.render(label, True, SCORE_LABEL_COLOR)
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

# Where notes should be hit, as a fraction of screen height (on every track)
HIT_LINE_Y = 0.90

Z_NEAR = 1.0  # Depth of the hit line. Each track works out the depth of its far end (see Track).

# How fast notes move as they reach the hit line, in screen heights per second. This is what
# sets how hard a song feels; the time a note spends on a track follows from it, so a
# longer track shows notes earlier without making them faster at the hit line.
HIT_LINE_SPEED = 0.675
MISS_WINDOW_NS = 150_000_000  # Time past the end of a note before removing it
SONG_END_DELAY_NS = 3_000_000_000  # Time after the last note before the song can end

# The tracks the notes travel down, drawn over the background (see Track.make_track_images)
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

# Player 1's lanes (the chair), left to right: note image and color. The colors match the
# note images, so update both when recoloring a lane.
LANE_NOTE_IMAGES = {
    Lane.A: "red_button.png",
    Lane.B: "orange_button.png",
    Lane.C: "purple_button.png",
    Lane.D: "blue_note.png",
}
LANE_COLORS = {
    Lane.A: (245, 20, 20),
    Lane.B: (255, 125, 0),
    Lane.C: (190, 0, 240),
    Lane.D: (0, 130, 255),
}
# Player 2's lanes (the drum pads), left to right. There are no drum note images, so the
# notes are DRUM_NOTE_IMAGE recolored to these.
DRUM_LANE_COLORS = (
    (255, 205, 0),  # Left pad: yellow
    (0, 215, 215),  # Right pad: cyan
)
DRUM_NOTE_IMAGE = "orange_button.png"
# Each player's color, for their panel and name in the game and menus
PLAYER_COLORS = ((255, 150, 60), (90, 225, 225))

HIT_COLOR = (40, 255, 90)
MISS_COLOR = (255, 30, 30)

# Timing zones (see Track): the ring around the inside of a zone, as a fraction of a note's width
ZONE_RING_FRACTION = 0.035 / 0.68
ZONE_DIM = 0.65         # Brightness of a zone that isn't pressed (1.0 = full lane color)
ZONE_GLOW_SCALE = 1.2  # Halo radius as a multiple of the ring's outer radius
ZONE_SUPERSAMPLE = 3

# Extended note tails
TAIL_NOTE_FILL = 0.22 / 0.68  # Width of the path as a fraction of a note's width
TAIL_ALPHA = 200          # Opacity of the path (0-255)
TAIL_HELD_WHITEN = 0.45   # How much whiter the path gets while the note is held (0.0-1.0)
TAIL_END_FILL = 0.42      # Width of the end marker as a fraction of a note's width
TAIL_SLICES = 12          # Pieces the path is drawn in, for fading towards the top of the track

# Lane panels: the panels behind the timing zones showing which lane is being played
LANE_ZONE_TOP = 0.845     # Top and bottom of the panels, as fractions of screen height
LANE_ZONE_BOTTOM = 1.0
LANE_ZONE_GAP = 0.05      # Gap between neighboring panels, as a fraction of a lane's width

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
HIT_LABEL_FULL_SIZE_LANE = 0.28 # Labels are shrunk in lanes narrower than this (a fraction of screen height)
HIT_LABEL_FONT = game_font(round(HEIGHT * 0.045 * HIT_LABEL_POP_SCALE))
HIT_LABEL_OUTLINE_COLOR = (10, 5, 30)
HIT_LABEL_OUTLINE_PX = max(1, round(HEIGHT * 0.004))
hit_labels = {
    hit_type: render_outlined(HIT_LABEL_FONT, text, color, HIT_LABEL_OUTLINE_COLOR, HIT_LABEL_OUTLINE_PX)
    for hit_type, (text, color) in HIT_LABELS.items()
}

# Sparks that fly up from a timing zone when a note is hit
SPARK_COUNTS = {HitType.PERFECT: 28, HitType.GREAT: 18, HitType.NICE: 10}  # Sparks per hit
SPARK_LIFE_NS = (400_000_000, 700_000_000)    # Each spark lives a random time in this range
SPARK_SPEED = (HEIGHT * 0.35, HEIGHT * 0.9)  # Starting speed range, in pixels per second
SPARK_SPREAD_DEGREES = 55                     # Furthest a spark flies from straight up
SPARK_GRAVITY = HEIGHT * 1.6                  # Pixels per second per second
SPARK_RADIUS = max(4, round(HEIGHT * 0.013))
SPARK_FADE_STEPS = 8

# Track shapes, as (y, left edge x, right edge x) at the far end and at the bottom of the
# screen (see Track)
SOLO_TRACK_TOP = (0.400, 0.450, 0.550)
SOLO_TRACK_BOTTOM = (1.000, 0.158, 0.843)
NOTE_FILL = 0.68  # Note width as a fraction of its lane's width, on every track
# In 2-player songs the guitar (player 1, 4 lanes) and drums (2 lanes) are side by side, with
# every lane the same width so guitar notes and drum notes are the same size. The width at
# the top is in the same proportion to the bottom as on the 1-player track, so notes are
# visible from just as far away.
DUO_LANE_WIDTH_BOTTOM = 0.139  # One lane's width at the bottom of the screen, as a fraction of screen width
DUO_LANE_WIDTH_TOP = DUO_LANE_WIDTH_BOTTOM * (SOLO_TRACK_TOP[2] - SOLO_TRACK_TOP[1]) / (SOLO_TRACK_BOTTOM[2] - SOLO_TRACK_BOTTOM[1])
DUO_GAP_LANES = 0.75           # Space between the two tracks, in lane widths
(DUO_GUITAR_TOP, DUO_GUITAR_BOTTOM), (DUO_DRUMS_TOP, DUO_DRUMS_BOTTOM) = side_by_side(
    SOLO_TRACK_TOP[0], SOLO_TRACK_BOTTOM[0], DUO_LANE_WIDTH_TOP, DUO_LANE_WIDTH_BOTTOM,
    (PLAYER_LANE_COUNTS[PLAYER_1], PLAYER_LANE_COUNTS[PLAYER_2]), DUO_GAP_LANES)

guitar_note_images = [load_note_image(filename) for filename in LANE_NOTE_IMAGES.values()]
drum_note_images = [tinted_note_image(DRUM_NOTE_IMAGE, color) for color in DRUM_LANE_COLORS]
# Each player's track, for 1-player and 2-player songs, indexed by player
SOLO_TRACKS = (
    Track(SOLO_TRACK_TOP, SOLO_TRACK_BOTTOM, tuple(LANE_COLORS.values()), guitar_note_images, NOTE_FILL),
)
DUO_TRACKS = (
    Track(DUO_GUITAR_TOP, DUO_GUITAR_BOTTOM, tuple(LANE_COLORS.values()), guitar_note_images, NOTE_FILL),
    Track(DUO_DRUMS_TOP, DUO_DRUMS_BOTTOM, DRUM_LANE_COLORS, drum_note_images, NOTE_FILL),
)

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

# Big logo-style callouts: the countdown, in the middle above the track(s), and streak milestones
CALLOUT_Y = 0.29          # Height of their centers, above the far end of the track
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

# Streak: shown under the score (1 player) or in each player's panel (2 players), with a
# callout at each milestone
STREAK_MIN_SHOWN = 2               # Hide the streak below this
STREAK_FONT = game_font(round(HEIGHT * 0.04))
STREAK_CALLOUT_NS = 1_300_000_000  # How long a milestone callout lasts
streak_callouts = {
    milestone: render_logo([(f"{milestone} Note Streak!", round(HEIGHT * 0.075 * CALLOUT_POP_SCALE))])
    for milestone in (10, 25, 50, 100)
}

# Player panels (2-player songs only): one beside the far end of each track
PLAYER_PANEL_SIZE = (round(HEIGHT * 0.3), round(HEIGHT * 0.15))
PLAYER_PANEL_X = 0.15              # Center of the guitar's panel, as a fraction of screen width; the drums' is mirrored
PLAYER_PANEL_Y = 0.36              # Center of both panels, as a fraction of screen height
PLAYER_NAME_FONT = game_font(round(HEIGHT * 0.04))
PLAYER_SCORE_FONT = game_font(round(HEIGHT * 0.06))
PLAYER_CALLOUT_SCALE = 0.7         # Streak callouts are smaller beside the tracks than in the middle

def play_level(song: StaticSong, num_players: int, song_start_time_ns, game_state: GameState, game_state_lock: threading.Lock) -> str:
    # Plays a song until it ends, with one track per player. Returns how it ended:
    # - "finished": the song played to the end, so the score counts
    # - "back": the player left early (held the button facing backwards, or pressed Esc)
    # - "quit": the window was closed
    tracks = SOLO_TRACKS if num_players == 1 else DUO_TRACKS
    players = range(num_players)
    displayed_songs = [DisplayedSong.fromNotes(song.part(player)) for player in players]
    # The song is over once its last note (including any hold) has passed and the music has stopped
    last_note_end_ns = max((note.timestamp + note.duration for player in players for note in song.part(player)), default=0)
    score_display = ScoreDisplay("SCORE" if num_players == 1 else "TEAM SCORE")
    hit_sparks = [HitSparks(track) for track in tracks]
    if num_players == 1:
        streak_display = StreakDisplay((WIDTH // 2, round(HEIGHT * CALLOUT_Y)))
    else:
        panel_y = round(HEIGHT * PLAYER_PANEL_Y)
        player_panels = [
            PlayerPanel(PLAYER_1, (round(WIDTH * PLAYER_PANEL_X), panel_y)),
            PlayerPanel(PLAYER_2, (round(WIDTH * (1 - PLAYER_PANEL_X)), panel_y)),
        ]
    exit_notification = ExitNotification()
    print(f"Now playing: {song.name} ({num_players} player{'s' if num_players > 1 else ''})")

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
        for displayed_song, track in zip(displayed_songs, tracks):
            displayed_song.spawn_notes(song_time_ns, track.travel_time_ns)
            displayed_song.drop_passed_notes(song_time_ns, MISS_WINDOW_NS)

        screen.blit(bg_image, (0, 0))

        # Copy what this frame needs, so the lock isn't held while drawing
        with game_state_lock:
            team_score = game_state.score
            lane_states = [[replace(lane_state) for lane_state in player_state.lane_states] for player_state in game_state.players]
            scores = [player_state.score for player_state in game_state.players]
            streaks = [player_state.streak for player_state in game_state.players]
            pointed_lane = game_state.hovered_lane
            facing_back = game_state.facing_back
            exit_hold_start_ns = game_state.exit_hold_start_ns
            # Take the newly hit and released notes off the lists, so each is only handled once
            hit_ids = [set(player_state.hide_ids) for player_state in game_state.players]
            release_ids = [set(player_state.release_ids) for player_state in game_state.players]
            for player_state in game_state.players:
                player_state.hide_ids.clear()
                player_state.release_ids.clear()

        for player in players:
            hide_hit_notes(displayed_songs[player], hit_ids[player], release_ids[player])

        # Holding the button while facing backwards for long enough leaves the song
        exit_hold_fraction = 0.0
        if exit_hold_start_ns is not None:
            exit_hold_fraction = min(1.0, (time.monotonic_ns() - exit_hold_start_ns) / EXIT_HOLD_NS)
            if exit_hold_fraction >= 1.0:
                pygame.mixer.music.stop()
                return "back"

        for player, track in enumerate(tracks):
            track.draw_surface(song_time_ns)

            # Light up the lane being played: where the chair points, or the drum pads held
            if player == PLAYER_1:
                lit_lanes = {pointed_lane}
            else:
                lit_lanes = {lane for lane, lane_state in enumerate(lane_states[player]) if lane_state.pressed}
            track.draw_lane_panels(lit_lanes)

            # Drawn before the notes so they pass over the zones
            track.draw_timing_zones(lane_states[player], song_time_ns)
            track.draw_notes(displayed_songs[player], song_time_ns)

            # Sparks from each new hit, over the notes
            hit_sparks[player].update(lane_states[player])
            hit_sparks[player].draw(song_time_ns)

            track.draw_hit_labels(lane_states[player], song_time_ns)

        progress = song_time_ns / last_note_end_ns if last_note_end_ns > 0 else 0.0
        score_bottom = score_display.draw(team_score, song_time_ns, progress)
        if num_players == 1:
            streak_display.draw(streaks[PLAYER_1], song_time_ns, (WIDTH // 2, score_bottom + round(HEIGHT * 0.008)))
        else:
            for player, panel in enumerate(player_panels):
                panel.draw(scores[player], streaks[player], song_time_ns)
        draw_countdown(song_time_ns)
        exit_notification.draw(facing_back, exit_hold_fraction, song_time_ns)

        pygame.display.flip()

        frame_clock.tick(120)
