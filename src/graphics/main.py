# Where the pygame implementation will live

# Example import from shared models
from src.shared.models import StaticNote, StaticSong, DisplayedSong
import pygame
import time
from pathlib import Path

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
# Delta time in seconds since last frame, used for framerate-independent physics like speed of note
dt = 0

# Image setup
bg_image_path = Path("assets") / "images" / "background1.png"
bg_image = pygame.image.load(bg_image_path)
bg_image = pygame.transform.scale(bg_image, (WIDTH, HEIGHT))

note_image_path = Path("assets") / "images" / "blue_note.png"
note_image = pygame.image.load(note_image_path)
note_image = pygame.transform.scale(note_image, (WIDTH, HEIGHT))


while running:

    # poll for events
    # pygame.QUIT event means the user clicked X to close your window
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False

    screen.blit(note_image, (0, 0))

    pygame.display.flip()

pygame.quit()
    


