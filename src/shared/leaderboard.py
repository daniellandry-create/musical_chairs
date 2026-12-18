# Saved scores for each song, kept in leaderboard.json next to this file

from pathlib import Path
from datetime import datetime
import json

LEADERBOARD_PATH = Path(__file__).resolve().parent / "leaderboard.json"

# Each board's key maps to a list of entries: {"score": 1234, "date": "2026-12-17T14:05"}.
# Every song has a solo board and a 2-player board (see board_key), since two players'
# combined scores aren't comparable with one player's.
Leaderboard = dict[str, list[dict]]

def board_key(song_name: str, num_players: int = 1) -> str:
    # Solo boards use the song's name alone, as they always have, so older saved scores still count
    return song_name if num_players == 1 else f"{song_name} [{num_players} players]"

def load_leaderboard() -> Leaderboard:
    # Returns every saved score, or an empty leaderboard if none have been saved yet
    if not LEADERBOARD_PATH.exists():
        return {}

    try:
        with open(LEADERBOARD_PATH, "r") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        print(f"Could not read {LEADERBOARD_PATH}, starting with an empty leaderboard")
        return {}

def sorted_entries(entries: list[dict]) -> list[dict]:
    # Highest score first. Equal scores are listed in the order they were set.
    return sorted(entries, key=lambda entry: (-entry["score"], entry["date"]))

def top_scores(leaderboard: Leaderboard, song_name: str, count: int, num_players: int = 1) -> list[dict]:
    return sorted_entries(leaderboard.get(board_key(song_name, num_players), []))[:count]

def add_score(song_name: str, score: int, num_players: int = 1) -> int:
    # Saves a score on a song's board for that many players. Returns its rank on that board (0 = best).
    leaderboard = load_leaderboard()
    key = board_key(song_name, num_players)
    entry = {"score": score, "date": datetime.now().isoformat(timespec="minutes")}
    entries = sorted_entries(leaderboard.get(key, []) + [entry])
    leaderboard[key] = entries

    # Write to a temporary file first, so a crash mid-write can't wipe the saved scores
    temp_path = LEADERBOARD_PATH.with_suffix(".tmp")
    with open(temp_path, "w") as f:
        json.dump(leaderboard, f, indent=4)
    temp_path.replace(LEADERBOARD_PATH)

    return next(i for i, e in enumerate(entries) if e is entry)

def format_date(date: str) -> str:
    # "2026-12-17T14:05" -> "Dec 17, 2026"
    try:
        return datetime.fromisoformat(date).strftime("%b %d, %Y")
    except ValueError:
        return date
