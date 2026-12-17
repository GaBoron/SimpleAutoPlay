import unittest

from chart import DATA, Chart, library


@unittest.skipUnless(
    (DATA / "scene/scene.json").exists(), "requires the local Simple assets and OpenGL 3.3"
)
class Render(unittest.TestCase):
    def test_seek_reconstructs_the_same_particles_and_combo(self):
        from render import Renderer

        chart = Chart(library()["IFInfinity_OL"])
        renderer = Renderer(chart, 360)
        t = chart.hits[140] + 0.08
        hit = renderer.frame(t, 318).copy()
        later = renderer.frame(t + 40, 318).copy()
        self.assertFalse((hit == later).all())
        self.assertTrue((hit == renderer.frame(t, 318)).all())
        self.assertEqual(chart.score(len(chart.hits)), 1100000)

    def test_if_infinity_judgments_and_chord_dots(self):
        chart = Chart(library()["IFInfinity_OL"])
        self.assertEqual(len(chart.events), 3586)
        self.assertEqual(chart.chords[372666], 2)
        self.assertEqual(chart.chords[803000], 1)

    def test_device_aspect_keeps_hud_and_restores_gl_state(self):
        from render import Renderer

        chart = Chart(library()["IFInfinity_OL"])
        device = Renderer(chart, 360, 1.2, aspect="2038:1440")
        original = device.frame(110, 318).copy()
        self.assertEqual(original.shape, (360, 510, 4))
        self.assertGreater(original[27, 24, 0], 150)
        widescreen = Renderer(chart, 360, 1.2)
        widescreen.frame(110, 318)
        self.assertGreater(device.focal, widescreen.focal)
        self.assertTrue((device.frame(110, 318) == original).all())

    def test_note_pulses_before_the_hit(self):
        from render import Renderer

        chart = Chart(library()["IFInfinity_OL"])
        renderer = Renderer(chart, 1440, 1.2, aspect="2038:1440")

        def glow(beat, x, y):
            frame = renderer.frame(chart.clock.seconds(beat), 318)
            # Follow the right arm of the same cyan tap, outside its black dot.
            return frame[y - 60 : y + 60, x + 45 : x + 70, :3].mean()

        before = glow(354.94, 1677, 398)
        flash = glow(355.05, 1668, 466)
        fade = glow(355.8, 1618, 913)
        self.assertGreater(flash, before * 2)
        self.assertTrue(before < fade < flash - 10)

    def test_bloom_spreads_energy_beyond_emissive_pixels(self):
        import numpy as np

        from postfx import pipeline

        source = np.zeros((360, 640, 4), dtype=np.float16)
        source[:, 315:325, :3] = 8
        dest = np.empty(source.shape, dtype=np.uint8)
        pipeline(640, 360).process(source, (1.0, 1.0, 1.0), dest)
        self.assertGreater(int(dest[180, 330, 0]), int(dest[180, 520, 0]) + 8)
