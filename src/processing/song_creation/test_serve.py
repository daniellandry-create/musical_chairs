"""Check create-only saves in a temporary library, without touching game files."""

import json
from pathlib import Path
import tempfile
import unittest

from serve import save_copy


class CopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.song = {"name": "Test", "notes": [], "drum_notes": [
            {"timestamp": 123456789, "duration": 0, "lane": 1, "id": 0}
        ]}

    def test_copy_cannot_replace_an_existing_chart(self):
        save_copy(self.folder, "test.json", self.song)
        with self.assertRaises(FileExistsError):
            save_copy(self.folder, "test.json", {**self.song, "name": "Oops"})
        self.assertEqual(json.loads((self.folder / "test.json").read_text()), self.song)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_reject_invalid_files_and_notes(self):
        for name in ("../escape.json", "folder/song.json", "song.py", ".json"):
            with self.assertRaises(ValueError):
                save_copy(self.folder, name, self.song)
        self.song["drum_notes"][0]["lane"] = 2
        with self.assertRaises(ValueError):
            save_copy(self.folder, "test.json", self.song)
        self.assertEqual(list(self.folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
