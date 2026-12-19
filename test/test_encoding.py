import unittest
from unittest.mock import Mock, patch

import numpy as np

from simple_autoplay.chart import make_note
from simple_autoplay.export.encoding import (
    AccelerationError,
    Settings,
    render_video,
    worker_count,
)
from simple_autoplay.export.video import audio, hit_sounds


class HitSounds(unittest.TestCase):
    def test_stacked_sound_preserves_dynamics_and_muting_returns_raw_music(self):
        music = np.array([[8000, -8000], [4000, -4000]], dtype="<i2")
        tap = make_note("Taps", 0, {"end_beat": 1, "horizon_positions": [{}]}, None)
        chart = Mock(chords={1000: 3}, events=[(0, tap, 1)] * 3)
        chart.track.music.exists.return_value = True
        with patch("simple_autoplay.export.video.pcm", return_value=music):
            self.assertIs(audio(chart, None, 0), music)
            mixed = audio(chart, None, 2)
        self.assertGreater(mixed[0, 0], 32000)
        self.assertLess(mixed[0, 0], 32767)
        self.assertAlmostEqual(mixed[0, 0], 2 * int(mixed[1, 0]), delta=1)
        self.assertTrue(np.array_equal(mixed[:, 0], -mixed[:, 1]))

    def test_fast_taps_and_chords_retrigger_while_slides_have_a_short_cooldown(self):
        tap = make_note("Taps", 0, {"end_beat": 1, "horizon_positions": [{}]}, None)
        slide = make_note("Slides", 0, {"end_beat": 1, "horizon_positions": [{}]}, None)
        chart = Mock(
            chords={1000: 2},
            events=[
                (1, tap, 1),
                (1, tap, 1),
                (1, slide, 1),
                (1.005, slide, 1),
                (1.01, slide, 1),
                (1.03, tap, 1),
            ],
        )
        self.assertEqual(
            list(hit_sounds(chart)),
            [(48000, 0, 2 / 3), (48000, 0, 1), (48000, 1, 0.8), (48480, 1, 0.8), (49440, 0, 1)],
        )

    def test_drag_ticks_sound_independently_of_hold_and_release_flashes(self):
        positions = [{"beat": t} for t in (0, 1, 2)]
        for kind, expected in (("Drags", [0, 48000]), ("Holds", [0])):
            note = make_note(kind, 0, {"horizon_positions": positions}, None)
            chart = Mock(events=[(t, note, t) for t in (0, 1, 2)])
            self.assertEqual([index for index, _, _ in hit_sounds(chart)], expected)


class Export(unittest.TestCase):
    def test_parallelism_accounts_for_resolution_memory_and_short_clips(self):
        with patch("simple_autoplay.export.encoding.os.cpu_count", return_value=24):
            hd = worker_count(1920 * 1080, 6000, 5600)
            self.assertGreater(hd, 1)
            self.assertLess(worker_count(3840 * 2160, 6000, 5600), hd)
            self.assertEqual(worker_count(1920 * 1080, 6000, None), 1)
            self.assertEqual(worker_count(1920 * 1080, 60, 5600), 1)

    def test_auto_retries_encoder_failure_but_never_restarts_cancelled_export(self):
        cfg = Settings(1080, "16:9", 60, 1, True, 0, 2)

        def render(mode):
            return render_video(None, cfg, None, 120, mode, Mock(), None, Mock())

        with (
            patch("simple_autoplay.export.encoding.can_encode", return_value=True),
            patch("simple_autoplay.export.encoding.free_vram", return_value=2000),
            patch("simple_autoplay.export.encoding.render_segments") as segments,
        ):
            segments.side_effect = [
                AccelerationError(),
                ["clip.mp4"],
                AccelerationError(),
                InterruptedError(),
            ]
            self.assertEqual(render("auto"), ["clip.mp4"])
            self.assertEqual([call.args[5] for call in segments.call_args_list], [True, False])
            with self.assertRaises(AccelerationError):
                render("gpu")
            with self.assertRaises(InterruptedError):
                render("auto")
