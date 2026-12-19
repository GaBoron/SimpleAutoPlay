import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from simple_autoplay.chart import Chart, Clock, Track
from simple_autoplay.paths import DATA


def synthetic_chart(*, drag=False, decoration=False):
    track = Track("demo", "Demo", "Composer", "Normal", "", Path("demo.wav"), None)

    def tap(beat, pos):
        return {
            "velocity_line_index": 1,
            "can_trigger": True,
            "end_beat": beat,
            "horizon_positions": [{"beat": beat, "position": pos}],
            "colors": [
                {"beat": time, "color": "FFFFFF", "alpha": 1, "intensity": strength, "lerp_type": 1}
                for time, strength in [(0, 1), (1, 8), (2, 1)]
            ],
        }

    line = {
        "Offsets": [{}],
        "ControlPoints": [{"points": [{"x": -800}, {"x": 800}]}],
        "Rotations": [{}],
        "Scales": [{"sscale": 1}],
        "Ranges": [{"right_range": 1}],
        "end_beat": 8,
        "Colors": [{"color": "000000", "alpha": 1, "intensity": 1}],
        "Taps": [tap(3, 0.25), tap(3.0001, 0.75), tap(5, 0.5)],
        "Slides": [tap(5, 0.8)],
    }
    if decoration:
        line["Taps"][1]["can_trigger"] = False
    if drag:
        line["Taps"] = line["Slides"] = []
        line["Drags"] = [
            {
                "velocity_line_index": 1,
                "can_trigger": True,
                "horizon_positions": [{"beat": 1, "position": 0.2}, {"beat": 2, "position": 0.8}],
                "trigger_beats": [{"beat": 1.5}],
            }
        ]
    return Chart(
        track,
        {
            "normal_lines": [line],
            "global_controls": [{"background_colors": [{"color": "000000", "alpha": 1}]}],
            "velocity_line_map": {
                "velocity_map": {
                    "0": {"parameters": [{"a": 60, "t": 8}]},
                    "1": {"parameters": [{"a": 1, "t": 8}]},
                }
            },
        },
    )


class Chords(unittest.TestCase):
    def test_decorative_tap_changes_marker_without_adding_a_judgment(self):
        chart = synthetic_chart(decoration=True)
        self.assertEqual(chart.chords[3000], 2)
        self.assertEqual(chart.hits, [3, 5, 5])

    def test_group_nearby_taps_and_exclude_slides(self):
        chart = synthetic_chart()
        self.assertEqual(chart.chords[3000], 2)
        self.assertEqual(chart.chords[5000], 1)


@unittest.skipUnless(
    (DATA / "scene/scene.json").exists(), "requires the local Simple assets and OpenGL 3.3"
)
class Render(unittest.TestCase):
    def test_short_notes_follow_line_scale_at_equal_screen_lengths(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        line = chart.lines[0]
        renderer = Renderer(chart, 360, hud=False)
        pixels = renderer.width / 2000
        # At beat 1 the tap and slide due at beat 5 are at (0, 400) and (480, 400).
        y = round(renderer.height / 2 - 400 * pixels)
        split = round(renderer.width / 2 + 240 * pixels)
        # Keep the projected line 1600 units wide at every scale.
        for half_length, scale, body_width in [(1000, 0.8, 160), (800, 1, 200), (400, 2, 400)]:
            with self.subTest(scale=scale):
                line["ControlPoints"] = [{"points": [{"x": -half_length}, {"x": half_length}]}]
                line["Scales"] = [{"sscale": scale}]
                renderer.frame(1, 8)
                row = renderer.hdr[y, :, 0]
                # Measure the outer edges before bloom, including the two round caps.
                for section in (row[:split], row[split:]):
                    lit = (section > 0).nonzero()[0]
                    self.assertTrue(lit.size)
                    self.assertAlmostEqual(
                        lit[-1] - lit[0] + 1, (body_width + 20) * pixels, delta=2
                    )

    def test_text_fades_follow_song_seconds_across_tempo_changes_and_seeks(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        chart.clock = Clock([{"a": 120, "t": 4}, {"a": 90, "t": 6}])
        chart.texts = [
            {
                "text_content": "Cue",
                "start_beat": 1,
                "end_beat": 4,
                "in_beat": 0.5,
                "out_beat": 1,
                "text_color": "#FFFFFF",
            }
        ]
        renderer = Renderer(chart, 360, hud=False)
        with patch("simple_autoplay.rendering.render.text") as draw:
            for seconds, expected in [
                (0.75, 0),
                (1.25, 0.5),
                (2.5, 1),
                (3.75, 0.25),
                (4.1, 0),
                (1.5, 1),
            ]:
                with self.subTest(seconds=seconds):
                    draw.reset_mock()
                    renderer.frame(seconds, 6)
                    alpha = draw.call_args.args[5][-1] if draw.called else 0
                    self.assertAlmostEqual(alpha, expected)

    def test_rapid_hits_resume_current_combo_scale_and_then_settle(self):
        from simple_autoplay.rendering.scene import ComboAnimation

        animation = ComboAnimation([1, 1.08, 1.08, 1.16, 2])
        self.assertEqual(animation.scale(5, 2), 1)
        for i, hit in enumerate(animation.hits[1:4], 1):
            self.assertAlmostEqual(animation.scale(i, hit), animation.scale(i + 1, hit))
            self.assertGreater(animation.scale(i + 1, hit), 1.49)
        self.assertLess(animation.scale(4, 1.36), 1.1)
        self.assertEqual(animation.scale(4, 1.6), 1)

    def test_multiline_chart_text_is_independent_of_world_grading_and_hud(self):
        from simple_autoplay.rendering.render import Renderer
        from simple_autoplay.rendering.scene import chart_text_lines, runs

        chart = synthetic_chart()
        chart.global_control["post_process_parameters"] = [{"brightness": -100}]
        chart.texts = [
            {"end_beat": 3, "text_content": "Test\nTest", "text_color": "FF0000", "text_scale": 2}
        ]
        renderer = Renderer(chart, 360, hud=False)
        frame = renderer.frame(1, 8)
        self.assertTrue(frame[:180, :, 2].any())
        self.assertTrue(frame[180:, :, 2].any())
        self.assertFalse(frame[:, :, :2].any())
        self.assertFalse(renderer.frame(4, 8)[:, :, :3].any())
        lines = chart_text_lines("判定线" * 15, 36, 520)
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(lines), "判定线" * 15)
        for line in lines:
            self.assertLessEqual(sum(w for _, _, w in runs(line, 36, False)), 800)

    def test_autoplay_starts_at_full_accuracy_before_the_first_note(self):
        from simple_autoplay.rendering.render import Renderer

        renderer = Renderer(synthetic_chart(), 360)
        with patch("simple_autoplay.rendering.scene.text", return_value=80) as label:
            renderer.frame(0, 8)
        labels = [call.args[1] for call in label.call_args_list]
        self.assertIn("0000000", labels)
        self.assertIn("100.00%", labels)

    def test_drag_ticks_count_but_only_endpoints_flash(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart(drag=True)
        renderer = Renderer(chart, 360)
        self.assertEqual(chart.hits, [1, 1.5, 2])
        with patch("simple_autoplay.rendering.render.perfect") as flash:
            renderer.effects(1.75, 2)
            self.assertEqual([call.args[2] for call in flash.call_args_list], [0.75])
            renderer.effects(2, len(chart.hits))
        # The first effect has expired at one second. The middle tick never flashes.
        self.assertEqual([call.args[2] for call in flash.call_args_list], [0.75, 0])
        self.assertNotEqual(flash.call_args_list[0].args[1], flash.call_args_list[1].args[1])

    def test_emission_stops_at_release_but_live_particles_keep_moving(self):
        from simple_autoplay.rendering.scene import emissions

        system = {"delay": 0.125, "life": 0.5, "count": 0, "rate": 8}
        early = list(emissions(system, 0.625, stop=0.5))
        self.assertEqual(early, [(1, 0.25, 0.75), (2, 0.375, 0.5), (3, 0.5, 0.25)])
        self.assertEqual(list(emissions(system, 0.875, stop=0.5)), [(3, 0.5, 0.75)])
        self.assertEqual(list(emissions(system, 1, stop=0.5)), [])

    def test_released_drag_trail_survives_a_seek_then_fades(self):
        from simple_autoplay.rendering.render import Renderer

        renderer = Renderer(synthetic_chart(drag=True), 360, hud=False)
        with patch("simple_autoplay.rendering.render.perfect"):
            trail = renderer.frame(2.04, 8).copy()
            empty = renderer.frame(2.35, 8).copy()
            self.assertTrue(trail[:, :, :3].any())
            self.assertFalse(empty[:, :, :3].any())
            self.assertTrue((trail == renderer.frame(2.04, 8)).all())

    def test_world_particles_use_limits_gravity_and_camera_depth(self):
        from simple_autoplay.rendering import scene

        cfg = {
            "cone": True,
            "angle": 0,
            "radius": 0,
            "limit": 10,
            "dampen": 1,
            "gravity": 1,
            "drag": 0,
            "by_size": False,
            "by_speed": False,
            "spin_min": 0,
        }
        system = {"speed": 50, "spin": 0, "life": 1, "motion": cfg}
        with patch.dict(scene.SCENE, particles=[system]):
            scene.trajectory.cache_clear()
            self.addCleanup(scene.trajectory.cache_clear)
            p, z, spin = scene.particle_transform(0, 0, 0.5, 100, 1)
            self.assertLess(p.imag, 0)
            self.assertAlmostEqual(z, 1.5, delta=0.03)
            self.assertAlmostEqual(p.real, 100 / z)
            self.assertLess(abs(p.imag), scene.WORLD)
            self.assertEqual(spin, 0)

    def test_stationary_pulse_stays_on_contact_while_fragments_trail(self):
        from simple_autoplay.rendering.scene import particles

        canvas = Mock()
        trail = Mock(return_value=0j)
        for age, pos in [(0.36, 20 + 30j), (0.46, 60 + 90j)]:
            canvas.reset_mock()
            trail.reset_mock()
            particles(canvas, pos, age, 1, 1, trail)
            canvas.translate.assert_any_call(pos.real, pos.imag)
            self.assertTrue(any(0 < call.args[0] < age for call in trail.call_args_list))

    def test_seek_reconstructs_the_same_particles_and_combo(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        renderer = Renderer(chart, 360)
        t = chart.hits[1] + 0.08
        hit = renderer.frame(t, 8).copy()
        later = renderer.frame(t + 1, 8).copy()
        self.assertFalse((hit == later).all())
        self.assertTrue((hit == renderer.frame(t, 8)).all())
        self.assertEqual(chart.score(len(chart.hits)), 1100000)

    def test_aspect_switch_preserves_hud_and_gl_state(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        device = Renderer(chart, 360, aspect="4:3")
        original = device.frame(1, 8).copy()
        self.assertEqual(original.shape, (360, 480, 4))
        self.assertGreater(original[:50, :50, 0].max(), 150)
        widescreen = Renderer(chart, 360)
        widescreen.frame(1, 8)
        self.assertGreater(device.focal, widescreen.focal)
        self.assertTrue((device.frame(1, 8) == original).all())

    def test_ultrawide_adds_side_space_without_cutting_off_the_playfield(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        baseline = Renderer(chart, 360, hud=False)
        expected = baseline.frame(1, 8).copy()
        for aspect in ("2:1", "21:9", "3:1"):
            wide = Renderer(chart, 360, hud=False, aspect=aspect)
            self.assertEqual(wide.focal, baseline.focal)
            wide.frame(1, 8)
            offset = (wide.width - baseline.width) // 2
            # Bloom is resolution-dependent. Compare unfiltered world geometry.
            self.assertTrue(
                (wide.hdr[:, offset : offset + expected.shape[1]] == baseline.hdr).all()
            )
            wide.hud = True
            view = wide.frame(1, 8)
            self.assertGreater(view[:50, :50, 0].max(), 150)

    def test_animated_intensity_changes_bloom_before_judgment(self):
        from simple_autoplay.rendering.render import Renderer

        renderer = Renderer(synthetic_chart(), 360, hud=False)

        def energy(t):
            return renderer.frame(t, 8)[:, :, :3].mean()

        low, peak, decay = map(energy, [0.3, 1, 1.5])
        self.assertGreater(peak, decay)
        self.assertGreater(decay, low)

    def test_collapsed_arc_hides_taps_until_the_arc_opens(self):
        from simple_autoplay.rendering.render import Renderer

        chart = synthetic_chart()
        line = chart.lines[0]
        line.update(
            Shapes=[{"radius": 120, "rate": 1}],
            Degrees=[
                {"begin_degree": 15, "end_degree": 15},
                {"beat": 1, "begin_degree": 15, "end_degree": -165},
            ],
            Colors=[{"alpha": 0}],
        )
        renderer = Renderer(chart, 360, hud=False)
        closed = renderer.frame(0.9, 8).copy()
        opened = renderer.frame(1, 8).copy()
        self.assertFalse(closed[:, :, :3].any())
        self.assertTrue(opened[:, :, :3].any())
        self.assertTrue((closed == renderer.frame(0.9, 8)).all())

    def test_bloom_spreads_energy_beyond_emissive_pixels(self):
        import numpy as np

        from simple_autoplay.rendering.postfx import pipeline

        source = np.zeros((360, 640, 4), dtype=np.float16)
        source[:, 315:325, :3] = 8
        dest = np.empty(source.shape, dtype=np.uint8)
        pipeline(640, 360).process(source, (1.0, 1.0, 1.0), dest)
        self.assertGreater(int(dest[180, 330, 0]), int(dest[180, 520, 0]) + 8)
