import unittest
from math import isclose

from simple_autoplay.chart import Clock, Scroll, make_note
from simple_autoplay.rendering.long_notes import long_samples, note_position
from simple_autoplay.rendering.motion import (
    FAR,
    NEAR,
    Geometry,
    clipped_runs,
    color,
    ease,
    project_world,
    rgb,
    value,
)


class Timing(unittest.TestCase):
    def test_tempo_changes_are_measured_in_beats(self):
        clock = Clock([{"a": 120, "t": 4}, {"a": 60, "t": 3}])
        for beat, sec in [(0, 0), (3, 1.5), (4, 2), (6, 4), (9, 7)]:
            self.assertAlmostEqual(clock.seconds(beat), sec)
            self.assertAlmostEqual(clock.beat(sec), beat)

    def test_reversing_speed_and_global_origin(self):
        data = {"parameters": [{"type": 1, "a": 4, "b": -4, "t": 4}, {"a": -2, "t": 2}]}
        local = Scroll(data)
        self.assertEqual(local.distance(22, 20), 4)
        self.assertEqual(local.distance(24, 20), 0)
        self.assertEqual(local.distance(27, 20), -6)
        self.assertEqual(Scroll({**data, "is_global": True}).distance(2, 20), 4)

    def test_long_note_ticks_do_not_promote_decorations_to_hits(self):
        raw = {
            "horizon_positions": [{"beat": 10}, {"beat": 14}],
            "trigger_beats": [{"beat": 10}, {"beat": 12}],
        }
        self.assertFalse(make_note("Drags", 0, raw, None).triggers)
        raw["can_trigger"] = True
        note = make_note("Drags", 0, raw, None)
        self.assertEqual((note.head, note.end, note.triggers), (10, 14, (10, 12, 14)))
        raw["trigger_beats"] += [{"beat": 14}, {"beat": 15}]
        self.assertEqual(make_note("Drags", 0, raw, None).triggers, (10, 12, 14))
        raw.pop("trigger_beats")
        self.assertEqual(make_note("Holds", 0, raw, None).triggers, (10, 14))

    def test_near_duplicate_release_keeps_exact_endpoint(self):
        raw = {
            "can_trigger": True,
            "horizon_positions": [{"beat": 416}, {"beat": 419.00003}],
            "trigger_beats": [{"beat": t} for t in (416.00001, 418, 418.00002, 418.001, 419)],
        }
        self.assertEqual(make_note("Drags", 0, raw, None).triggers, (416, 418, 418.001, 419.00003))


class LongNotes(unittest.TestCase):
    def setUp(self):
        self.geo = Geometry(
            {
                "Offsets": [{}],
                "Rotations": [{}],
                "Scales": [{"sscale": 1}],
                "Ranges": [{"right_range": 1}],
                "ControlPoints": [{"points": [{}, {"x": 100}]}],
            },
            0,
        )
        self.scroll = Scroll({"parameters": [{"a": 1, "t": 10}]})

    def note(self, *keys):
        return make_note("Holds", 0, {"horizon_positions": keys}, self.scroll)

    def body(self, note, beat):
        return [p for p, _ in long_samples(note, self.geo, beat, 100, beat)]

    def test_legacy_slide_moves_its_head_across_the_line(self):
        note = self.note({"beat": 1}, {"beat": 3, "position": 1})
        self.assertEqual(self.body(note, 0), [100j, 100 + 300j])
        self.assertEqual(self.body(note, 2), [50, 100 + 100j])
        self.assertEqual(note_position(note, 2), 0.5)
        self.assertEqual(note_position(note, 3), 1)

    def test_legacy_path_bends_between_world_controls_then_consumes_them(self):
        note = self.note({"beat": 1}, {"beat": 2, "position": 1}, {"beat": 3})
        points = self.body(note, 0)
        self.assertEqual(len(points), 64)
        self.assertAlmostEqual(points[16], 56.25 + 143.75j)
        self.assertEqual(points[32], 100 + 200j)
        self.assertEqual(points[-1], 300j)
        self.assertEqual(self.body(note, 2), [100, 100j])

    def test_eased_path_retains_linear_intervals_and_instant_turns(self):
        note = self.note(
            {"beat": 1},
            {"beat": 2, "position": 1, "lerp_type": 5},
            {"beat": 2, "position": 0.25},
            {"beat": 3, "position": 0.75},
        )
        points = self.body(note, 1.5)
        self.assertEqual(points[0], 25)
        self.assertEqual(points[16:18], [100 + 50j, 25 + 50j])
        self.assertEqual(points[-1], 75 + 150j)
        self.assertEqual(self.body(note, 2)[0], 25)
        self.assertEqual(note_position(note, 2.5), 0.5)
        self.assertEqual(self.body(note, 2.5)[0], 50)

    def test_incoming_exponential_hold_uses_the_same_head_as_its_body(self):
        note = self.note({"beat": 1}, {"beat": 3, "position": 1, "lerp_type": 17})
        self.assertEqual(note_position(note, 0), note_position(note, 1))
        self.assertEqual(self.body(note, 0)[0], self.geo.position(note_position(note, 0), 100))


class Motion(unittest.TestCase):
    def test_camera_clips_strokes_before_perspective_divide(self):
        samples = [project_world(1 + 2j, z) for z in (-1, FAR + 2, 1, -1)]
        first, second = clipped_runs(samples)
        self.assertEqual([z for _, z in first], [NEAR, FAR])
        self.assertEqual([z for _, z in second], [FAR, 1, NEAR])
        for p, z in first + second:
            self.assertAlmostEqual(p * z, 1 + 2j)
        self.assertFalse(list(clipped_runs([project_world(5j, z) for z in (-1, 0)])))

    def test_unknown_curves_share_the_exponential_transition(self):
        self.assertEqual(ease(164, 0.25), 1 / 64)
        self.assertEqual(ease(228, 0.75), 63 / 64)
        self.assertEqual(ease(17, 0), 1 / 1024)
        self.assertEqual(ease(16, 1), 1 - 1 / 1024)

    def test_invalid_color_codes_do_not_add_light(self):
        for s in ("F", "FF00", "-5", " 12345", "##abcdef", "0010zz"):
            self.assertEqual(rgb(s), (0, 0, 0))
        self.assertEqual(rgb("#aBcD00"), rgb("ABCD00"))
        self.assertEqual(color([{"color": "FF00", "alpha": 0.5}], 0), (0, 0, 0, 0.5))

    def test_omitted_zero_beat_can_follow_a_negative_keyframe(self):
        keys = [{"beat": -2, "position": 1}, {"lerp_type": 1}]
        self.assertEqual(value(keys, -1, "position"), 0.5)

    def test_notes_follow_distance_around_a_corner(self):
        line = {
            "Offsets": [{}],
            "Rotations": [{}],
            "Scales": [{"sscale": 1}],
            "Ranges": [{"right_range": 1}],
            "ControlPoints": [{"points": [{}, {"x": 100}, {"x": 100, "y": 100}]}],
        }
        g = Geometry(line, 0)
        # Reference distances from a dense polyline of the two Hermite segments.
        self.assertAlmostEqual(g.curve.length, 204.099, places=2)
        self.assertLess(abs(g.position(0.25) - (50.615 - 6.311j)), 0.01)
        self.assertAlmostEqual(g.position(0.5), 100)
        self.assertLess(abs(g.position(0.75) - (106.311 + 49.385j)), 0.01)

    def test_short_body_moves_as_one_arc_and_marker_uses_the_clipped_midpoint(self):
        line = {
            "Offsets": [{}],
            "Shapes": [{"radius": 220, "rate": 1}],
            "Degrees": [{"end_degree": 180}],
        }
        g = Geometry(line, 0)
        (marker, _), body = g.short_note(0, 0)
        (falling, _), moved = g.short_note(0, 80)
        # A 110-unit half chord spans 30 degrees. At u=0 only half the key fits.
        self.assertAlmostEqual(marker, g.position(15 / 180))
        self.assertAlmostEqual(falling - marker, 80j)
        pairs = list(zip(body, moved, strict=True))
        self.assertEqual(len(pairs), 16)
        for (start, _), (end, _) in pairs:
            self.assertAlmostEqual(end - start, 80j)

    def test_polygon_stops_at_last_whole_step_in_either_direction(self):
        line = {
            "Offsets": [{}],
            "Shapes": [{"radius": 100, "rate": 2}],
            "Degrees": [{"end_degree": 200, "delta_degree": 90}],
        }
        for direction in (1, -1):
            line["Degrees"][0]["end_degree"] = direction * 200
            samples = list(Geometry(line, 0).line_samples())
            self.assertEqual(len(samples), 3)
            self.assertAlmostEqual(samples[1][0], direction * 200)
            self.assertAlmostEqual(samples[-1][0], -100j)

    def test_immediate_cut_and_explicit_start(self):
        keys = [
            {"position": 1},
            {"beat": 4, "position": 2},
            {
                "beat": 8,
                "start_position": 8,
                "is_start_state_available": True,
                "position": 4,
                "lerp_type": 1,
            },
        ]
        self.assertEqual(value(keys, 3.99, "position"), 1)
        self.assertEqual(value(keys, 6, "position"), 6)
        self.assertEqual(value(keys, 8, "position"), 4)

    def test_hdr_highlights_survive_until_tone_mapping(self):
        c = color([{"alpha": 0.7, "color": "#ffffff", "intensity": 6}], 0)
        self.assertEqual(c, (1530, 1530, 1530, 0.7))

    def test_equal_spans_do_not_stretch_notes_at_outer_controls(self):
        line = {
            "Offsets": [{}],
            "Ranges": [{"right_range": 1}],
            "Rotations": [{}],
            "Scales": [{"sscale": 1}],
            "ControlPoints": [{"points": [{"x": x} for x in range(-800, 801, 400)]}],
        }
        geo = Geometry(line, 0)
        for center in (0.125, 0.5, 0.875):
            self.assertAlmostEqual(
                abs(geo.position(center + 0.0625) - geo.position(center - 0.0625)), 200
            )

    def test_circle_starts_at_top_and_turns_clockwise(self):
        line = {
            "Offsets": [{}],
            "Shapes": [{"radius": 100, "rate": 1}],
            "Degrees": [{"end_degree": 360}],
        }
        g = Geometry(line, 0)
        self.assertAlmostEqual(abs(g.position(0) - 100j), 0)
        self.assertAlmostEqual(abs(g.position(0.25, 40) - 140), 0)

    def test_intensity_pulse_and_opacity_are_independent(self):
        keys = [
            {"color": "ff8000", "intensity": 1, "alpha": 1},
            {"beat": 2, "color": "ff8000", "intensity": 30, "alpha": 1, "lerp_type": 1},
            {"beat": 4, "color": "ff8000", "intensity": 1, "alpha": 0, "lerp_type": 1},
        ]
        self.assertEqual(color(keys, 2), (7650, 3840, 0, 1))
        self.assertEqual(color(keys, 1)[:3], color(keys, 3)[:3])
        self.assertEqual(color(keys, 3)[3], 0.5)
        self.assertEqual(color(keys, 4)[3], 0)

    def test_flip_changes_perspective_and_keeps_hit_location(self):
        line = {
            "ControlPoints": [{"points": [{"x": -800}, {"x": 800}]}],
            "Offsets": [{}],
            "Ranges": [{"right_range": 1}],
            "Scales": [{"sscale": 1}],
            "Rotations": [{}],
            "NoteFlips": [{"flip_degree": 90}],
        }
        g = Geometry(line, 0)
        p = g.position(0.75)
        q = g.position(0.75, 700)
        self.assertEqual(p, 400 + 0j)
        self.assertTrue(isclose(q.imag, 0, abs_tol=1e-5))
        self.assertLess(q.real, 300)
        self.assertGreater(q.real, 0)
