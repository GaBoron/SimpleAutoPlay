import unittest
from unittest.mock import Mock, patch

from simple_autoplay.export.encoding import (
    AccelerationError,
    Settings,
    render_video,
    worker_count,
)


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
