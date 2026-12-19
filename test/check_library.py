"""Opt-in regression checks against the locally extracted library. No output files."""

import math
import unittest
import wave
from itertools import pairwise

import numpy as np

from simple_autoplay.chart import Chart, library
from simple_autoplay.export.video import audio
from simple_autoplay.rendering.long_notes import long_samples, note_position
from simple_autoplay.rendering.motion import Geometry
from simple_autoplay.rendering.render import Renderer

MOTION_KEYS = (
    "Degrees",
    "Shapes",
    "ControlPoints",
    "Offsets",
    "NoteFlips",
    "Ranges",
    "Rotations",
    "Scales",
)


def key_times(line):
    return sorted({p.get("beat", 0) for field in MOTION_KEYS for p in line.get(field, [])})


def sample_times(chart, duration):
    marks = {duration * i / 10 for i in range(11)}
    if chart.hits:
        marks.update((chart.hits[0] - 0.03, chart.hits[0] + 0.27, chart.hits[-1] + 0.15))
    if chart.bins:
        busy = max(chart.bins, key=lambda t: len(chart.bins[t]))
        marks.update((busy + 0.2, busy + 0.7))
    longest = max((n for n in chart.notes if n.long), key=lambda n: n.end - n.head, default=None)
    if longest:
        marks.add(chart.clock.seconds(longest.head) + 0.12)
        marks.add(chart.clock.seconds(longest.end) + 0.06)
    marks.update((s.get("start_beat", 0) + s["end_beat"]) / 2 for s in chart.texts)
    # Spread extra samples across the chart, including unusual camera changes.
    extra = sorted({chart.clock.seconds(b) for line in chart.lines for b in key_times(line)})
    marks.update(extra[:: max(1, math.ceil(len(extra) / 48))])
    return sorted(t for t in marks if 0 <= t <= duration)


class LibraryRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracks = library()
        if not cls.tracks:
            raise ValueError("本地曲库为空")

    def test_motion_keys_and_midpoints(self):
        for track in self.tracks.values():
            chart = Chart(track)
            for index, line in enumerate(chart.lines):
                with self.subTest(chart=track.id, line=index):
                    keys = key_times(line)
                    for beat in keys + [(a + b) / 2 for a, b in pairwise(keys)]:
                        geo = Geometry(line, beat)
                        samples = (
                            zip(geo.points, geo.depths)
                            if index >= chart.flip_start
                            else geo.line_samples()
                        )
                        for pos, depth in samples:
                            self.assertTrue(math.isfinite(pos.real + pos.imag + depth), beat)

    def test_long_notes_meet_their_markers(self):
        for track in self.tracks.values():
            chart = Chart(track)
            for note in chart.notes:
                if not note.long:
                    continue
                with self.subTest(chart=track.id, line=note.line, head=note.head):
                    span = note.end - note.head
                    for beat in (note.spawn, note.head + span * 0.4, note.end - span * 0.005):
                        if beat >= note.end:
                            continue
                        geo = Geometry(chart.lines[note.line], beat)
                        base = note.scroll.distance(beat, note.spawn)
                        height = (
                            note.scroll.distance(max(note.head, beat), note.spawn) - base
                        ) * 100
                        expected = geo.position(note_position(note, beat), height)
                        body = long_samples(note, geo, beat, 100, base)
                        self.assertLess(abs(next(body)[0] - expected), 0.001, beat)
                        for pos, depth in body:
                            self.assertTrue(math.isfinite(pos.real + pos.imag + depth), beat)

    def test_random_access_and_mix(self):
        for track in self.tracks.values():
            with self.subTest(chart=track.id):
                chart = Chart(track)
                if track.music.exists():
                    with wave.open(str(track.music)) as source:
                        frames = source.getnframes()
                        duration = frames / source.getframerate()
                    samples = audio(chart, None, 0.3)
                    self.assertEqual(samples.shape, (frames, 2))
                    self.assertGreater(samples.min(), -32768)
                    self.assertLess(samples.max(), 32767)
                else:
                    duration = max(chart.hits, default=0) + 2
                times = sample_times(chart, duration)
                for gpu in (True, False):
                    with self.subTest(gpu=gpu):
                        renderer = Renderer(
                            chart, 540 if gpu else 360, gpu=gpu, aspect="16:9" if gpu else "4:3"
                        )
                        try:
                            middle = times[len(times) // 2]
                            reference = renderer.frame(middle, duration).copy()
                            for t in times if gpu else (times[0], middle, times[-1]):
                                renderer.frame(t, duration)
                                if not gpu:
                                    self.assertTrue(np.isfinite(renderer.hdr).all(), t)
                            self.assertTrue(
                                np.array_equal(reference, renderer.frame(middle, duration))
                            )
                        finally:
                            renderer.close()
