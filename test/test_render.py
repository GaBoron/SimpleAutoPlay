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

    def test_bloom_spreads_energy_beyond_emissive_pixels(self):
        import numpy as np

        from postfx import pipeline

        source = np.zeros((360, 640, 4), dtype=np.float16)
        source[:, 315:325, :3] = 8
        dest = np.empty(source.shape, dtype=np.uint8)
        pipeline(640, 360).process(source, (1.0, 1.0, 1.0), dest)
        self.assertGreater(int(dest[180, 330, 0]), int(dest[180, 520, 0]) + 8)
