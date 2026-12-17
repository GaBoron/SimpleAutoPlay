import unittest
from pathlib import Path
from unittest.mock import patch

from chart import library
from selection import group_tracks


class Library(unittest.TestCase):
    def test_chapter_display_order_song_order_and_chart_credits(self):
        tables = {
            "Chapter": [
                {"Index": "1", "ChapterTitle": "甲", "DisplayIndex": "2"},
                {"Index": "8", "ChapterTitle": "乙", "DisplayIndex": "1"},
            ],
            "Music": [
                {"MusicName": "Early", "ChapterIndex": "1", "Order": "1"},
                {"MusicName": "Alpha", "ChapterIndex": "8", "Order": "2"},
                {
                    "MusicName": "Beta",
                    "ChapterIndex": "8",
                    "Order": "1",
                    "Illustrator": "画师",
                    "Composer": "Artist",
                },
            ],
            "Chart": [
                {"ChartPath": "Beta_CL", "HardNumber": "9+", "HardIndex": "2", "Charter": "Mapper"},
                {"ChartPath": "Beta_SP", "HardNumber": "1", "HardIndex": "0", "Charter": "Other"},
            ],
        }
        charts = [
            Path(name + ".json")
            for name in ("Early_SP", "Alpha_SP", "Beta_CL", "Beta_SP", "Extra_CL")
        ]
        with (
            patch("chart.rows", side_effect=tables.__getitem__),
            patch.object(Path, "glob", lambda path, pattern: charts if pattern == "*.json" else []),
        ):
            tracks = library()
        self.assertEqual(list(tracks), ["Beta_SP", "Beta_CL", "Alpha_SP", "Early_SP", "Extra_CL"])
        groups = group_tracks(tracks.values(), "乙")
        self.assertEqual([len(group) for group in groups], [2, 1])
        self.assertEqual(
            group_tracks(tracks.values(), "乙", "画师 artist mapper 9+"), [[tracks["Beta_CL"]]]
        )
        self.assertEqual(group_tracks(tracks.values(), "甲", "mapper"), [])
        self.assertEqual(tracks["Extra_CL"].chapter_title, "未收录")
