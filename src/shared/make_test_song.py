# Builds "Test Song": a ~30 second song with no music, for testing the game.
# Writes its notes to song_jsons/test_song.json and a plain album cover to
# graphics/assets/images/album_covers/test_song.png.
#
# Run from the repository root:  python -m src.shared.make_test_song

import json
import os
from pathlib import Path

NS = 10**9
A, B, C, D = 0, 1, 2, 3  # Lanes, left to right

# (start time in seconds, lane, hold length in seconds: 0 for a plain note)
NOTES = [
    # 2-9 s: one note a second, sweeping across the lanes and back
    *[(2.0 + i, lane, 0) for i, lane in enumerate((A, B, C, D, C, B, A, B))],
    # 10-17.5 s: twice as fast, moving between neighboring lanes
    *[(10.0 + 0.5 * i, lane, 0) for i, lane in enumerate((C, C, D, D, C, B, A, A, B, B, C, D, C, B, A, B))],
    # 18.5-25.5 s: a held note in each lane
    (18.5, A, 1.0), (20.5, B, 1.0), (22.5, C, 1.0), (24.5, D, 1.0),
    # 26-27.2 s: quick repeats in one lane
    (26.0, B, 0), (26.4, B, 0), (26.8, B, 0), (27.2, B, 0),
    # 28-29.5 s: a final long hold
    (28.0, D, 1.5),
]

ROOT = Path(__file__).resolve().parent.parent
SONG_PATH = ROOT / "shared" / "song_jsons" / "test_song.json"
COVER_PATH = ROOT / "graphics" / "assets" / "images" / "album_covers" / "test_song.png"
FONT_PATH = ROOT / "graphics" / "assets" / "fonts" / "MetalMania-Regular.ttf"

def write_song():
    song = {
        "name": "Test Song",
        "audio_file": "",  # No music: just notes
        "difficulty": "Easy",
        "album_cover": COVER_PATH.name,
        "notes": [
            {"timestamp": round(start * NS), "lane": lane, "duration": round(hold * NS), "id": i}
            for i, (start, lane, hold) in enumerate(sorted(NOTES))
        ],
    }
    with open(SONG_PATH, "w") as f:
        json.dump(song, f, indent=4)
    print(f"Wrote {len(song['notes'])} notes to {SONG_PATH}")

def write_cover():
    # A solid teal square with "TEST" across it
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")  # No window needed
    import pygame
    pygame.init()
    size = 600
    cover = pygame.Surface((size, size))
    cover.fill((0, 150, 160))
    text = pygame.font.Font(FONT_PATH, 190).render("TEST", True, (255, 255, 255))
    cover.blit(text, text.get_rect(center=(size // 2, size // 2)))
    pygame.image.save(cover, COVER_PATH)
    print(f"Wrote cover to {COVER_PATH}")

if __name__ == "__main__":
    write_song()
    write_cover()
