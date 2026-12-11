# Library of static songs

from .models import StaticNote, StaticSong, Lane

STATIC_LIBRARY: tuple[StaticSong] = (
    StaticSong(
        "Mary Had a Little Lamb",
        (
            StaticNote(0, Lane.C, 0),
            StaticNote(500, Lane.B, 0),
            StaticNote(1000, Lane.A, 0),
            StaticNote(1500, Lane.B, 0),
            StaticNote(2000, Lane.C, 0),
            StaticNote(2500, Lane.C, 0),
            StaticNote(3000, Lane.C, 0),
            StaticNote(4000, Lane.B, 0),
            StaticNote(4500, Lane.B, 0),
            StaticNote(5000, Lane.B, 0),
            StaticNote(6000, Lane.C, 0),
            StaticNote(6500, Lane.D, 0),
            StaticNote(7000, Lane.D, 0),
            StaticNote(8000, Lane.C, 0),
            StaticNote(8500, Lane.B, 0),
            StaticNote(9000, Lane.A, 0),
            StaticNote(9500, Lane.B, 0),
            StaticNote(10000, Lane.C, 0),
            StaticNote(10500, Lane.C, 0),
            StaticNote(11000, Lane.C, 0),
            StaticNote(11500, Lane.A, 0),
            StaticNote(12000, Lane.B, 0),
            StaticNote(12500, Lane.B, 0),
            StaticNote(13000, Lane.C, 0),
            StaticNote(13500, Lane.B, 0),
            StaticNote(14000, Lane.A, 0),
        ),
    ),
)