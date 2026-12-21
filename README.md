# Musical Chairs

[Project blog](https://app.notion.com/p/scottpetersen/Ryan-and-Daniel-Musical-Chairs-43b1da996fce80a69b7edee8c4bfaf12) · [YouTube playlist](https://www.youtube.com/playlist?list=PLZmKB5_ppjtQ) · [Run locally](#run-locally) · [Chair schematic](#chair-schematic)

![Musical Chairs logo above a concert stage](docs/musical_chairs_logo_stage.png)

Musical Chairs is a rhythm game for one or two players. Turn the chair to choose one of four guitar lanes, then tap or hold the touch sensor in time with the music. A second player can join on two drum pads. Both controllers vibrate to give feedback.

## Run locally

With Python 3.11+, run `python3 -m pip install pygame pynput`. Create `src/processing/mp3s/` and add your own copies of `eye_of_the_tiger.mp3` and `life_is_a_highway.mp3`. The recordings are excluded from Git.

To play without the hardware, open two terminals at the repository root.

1. Start the keyboard emulator with `python3 -m src.processing.test_udp_sender`.
2. In the second terminal, launch the game with `python3 -m src.processing.run_receiver`.

Use **A S D F** for the menus and guitar, and **J K** for drums. To start the first song solo, press **A** (one player), **S** (play), then **D** (start).

## Project layout

The game and controller code live in [`src/`](src/).

| Folder | What's inside |
| --- | --- |
| [`esp32/`](src/esp32/) | Arduino firmware for the [chair](src/esp32/musical_chair_controller/) and [drum pads](src/esp32/drum_controller/), plus standalone [motion sensor](src/esp32/IMU_demo/) and [touch sensor](src/esp32/capacitive_touch_demo/) demos. |
| [`graphics/`](src/graphics/) | Pygame menus, scrolling notes, hit feedback and results screens. |
| [`graphics/assets/`](src/graphics/assets/) | [Fonts](src/graphics/assets/fonts/), [backgrounds and sprites](src/graphics/assets/images/), [album covers](src/graphics/assets/images/album_covers/) and [optional sound effects](src/graphics/assets/sounds/). |
| [`processing/`](src/processing/) | The [game launcher](src/processing/run_receiver.py), controller messages over Wi-Fi, note timing, scoring and keyboard recording. |
| [`processing/song_creation/`](src/processing/song_creation/) | [Chart Studio](src/processing/song_creation/README.md), a browser editor for placing guitar and drum notes against a song's waveform. |
| [`shared/`](src/shared/) | Game data models, song loading, leaderboards and the [playable JSON charts](src/shared/song_jsons/). |
| [`docs/`](docs/) | Stage artwork and the chair wiring schematic. |

## Chair wiring schematic

The ESP32-S3 reads the chair's orientation and touch sensor. One motor signals lane changes and the other signals note hits. [Open the full-resolution schematic](docs/chair_schematic.jpeg).

![Hand-drawn wiring diagram for the ESP32-S3, BNO08x motion sensor, capacitive touch sensor, power supply and vibration motors](docs/chair_schematic.jpeg)
