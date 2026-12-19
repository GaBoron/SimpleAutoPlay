import unittest
from pathlib import Path
from unittest.mock import patch

from simple_autoplay.chart import chart_constants, library
from simple_autoplay.ui.selection import group_tracks, song_info


class Library(unittest.TestCase):
    def sample_tracks(self):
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
                    "Title": "Beta Song",
                    "Chapter": "Chapter3",
                    "ChapterIndex": "8",
                    "Order": "1",
                    "Illustrator": "画师",
                    "Composer": "Artist",
                },
            ],
            "Chart": [
                {
                    "ChartPath": "Beta_CL",
                    "HardNumber": "9+",
                    "HardIndex": "2",
                    "Charter": "Mapper\xa0A",
                },
                {"ChartPath": "Beta_SP", "HardNumber": "1", "HardIndex": "0", "Charter": "Other"},
            ],
            "RksChartConstants": [
                {"chartId": "Beta_CL", "displayLevel": "9+", "chartConstant": "9.8"},
                {"chartId": "Beta_SP", "displayLevel": "1", "chartConstant": "1"},
            ],
        }
        charts = [
            Path(name + ".json")
            for name in ("Early_SP", "Alpha_SP", "Beta_CL", "Beta_SP", "Extra_CL")
        ]
        with (
            patch("simple_autoplay.chart.rows", side_effect=tables.__getitem__),
            patch.object(Path, "glob", lambda path, pattern: charts if pattern == "*.json" else []),
        ):
            return library()

    def test_chapter_display_order_song_order_and_chart_credits(self):
        tracks = self.sample_tracks()
        self.assertEqual(list(tracks), ["Beta_SP", "Beta_CL", "Alpha_SP", "Early_SP", "Extra_CL"])
        groups = group_tracks(tracks.values(), "乙")
        self.assertEqual([len(group) for group in groups], [2, 1])
        self.assertEqual(
            group_tracks(tracks.values(), "乙", "画师 artist mapper 9+"), [[tracks["Beta_CL"]]]
        )
        self.assertEqual(group_tracks(tracks.values(), "甲", "mapper"), [])
        self.assertEqual(tracks["Extra_CL"].chapter_title, "未收录")

    def test_song_info_includes_all_charts_when_search_matches_one(self):
        tracks = self.sample_tracks().values()
        [[match]] = group_tracks(tracks, query="mapper 9.8")
        self.assertEqual(
            song_info(match, tracks),
            "Beta Song\n\n"
            "曲师：Artist\n曲绘：画师\n章节：C3 乙\n\n"
            "难度：CL 9+ (9.8)\n谱师：Mapper A\n\n"
            "难度：SP 1 (1.0)\n谱师：Other",
        )

    def test_missing_or_mismatched_constants_do_not_invent_ratings(self):
        with patch("simple_autoplay.chart.rows", side_effect=FileNotFoundError):
            self.assertEqual(chart_constants(), {})
        with patch("simple_autoplay.chart.chart_constants", return_value={("Beta_CL", "9"): 9.3}):
            tracks = self.sample_tracks()
        self.assertEqual(tracks["Beta_CL"].difficulty_label, "CL 9+")
        self.assertEqual(
            song_info(tracks["Extra_CL"], tracks.values()),
            "Extra\n\n曲师：—\n曲绘：—\n章节：未收录\n\n难度：CL\n谱师：—",
        )
