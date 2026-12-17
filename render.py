"""Offscreen rendering in a 2000-unit-wide playfield."""

from bisect import bisect_right
from itertools import pairwise
from math import asin, ceil, sqrt

import numpy as np
import skia

from motion import Geometry, color, mix, point, rgb, value
from postfx import pipeline
from scene import ComboAnimation, ink, overlay, paint, particles, perfect, text

ASPECTS = ("16:9", "16:10", "3:2", "4:3", "1:1")
STROKE = 20
PAPER = (229, 229, 229, 1)


def aspect_ratio(text):
    try:
        w, h = map(int, text.strip().replace("：", ":").split(":"))
    except ValueError:
        raise ValueError("请按宽:高输入画幅，例如 16:9") from None
    if h <= 0 or not h <= w <= 3 * h:
        raise ValueError("画幅应在 1:1 到 3:1 之间")
    return w / h


def path(points):
    p = skia.Path()
    p.moveTo(points[0].real, points[0].imag)
    for z in points[1:]:
        p.lineTo(z.real, z.imag)
    return p


class Renderer:
    def __init__(self, chart, height, speed=1, hud=True, aspect="16:9", *, gpu=False):
        self.chart = chart
        self.combo_animation = ComboAnimation(chart.hits)
        self.height = height
        self.width = round(height * aspect_ratio(aspect) / 2) * 2
        self.aspect = aspect
        # The gameplay field spans the device width. FOV applies to its full height.
        self.field_height = 2000 * height / self.width
        self.focal = self.field_height * sqrt(3) / 2
        self.speed = speed
        self.hud = hud
        self.pixels = np.empty((height, self.width, 4), dtype=np.uint8)
        self.surface = skia.Surface(self.pixels, colorType=skia.ColorType.kBGRA_8888_ColorType)
        self.gpu = pipeline(self.width, height) if gpu else None
        if self.gpu:
            self.hdr = self.world = self.gpu.gpu_surface()
        else:
            self.hdr = np.empty((height, self.width, 4), dtype=np.float16)
            self.world = skia.Surface(self.hdr, colorType=skia.ColorType.kRGBA_F16_ColorType)
        self.canvas = self.world.getCanvas()
        self.ui = self.surface.getCanvas()
        for canvas in (self.canvas, self.ui):
            canvas.translate(self.width / 2, height / 2)
            canvas.scale(self.width / 2000, -self.width / 2000)

    def close(self):
        if self.gpu:
            self.gpu.release_gpu()
            self.gpu = None

    def stroke(self, samples, c, width):
        run = []
        for p, z in samples:
            if z < 0.003:
                self.ribbon(run, c, width)
                run = []
            elif not run or abs(p - run[-1][0]) > 1e-5:
                run.append((p, z))
        self.ribbon(run, c, width)

    def ribbon(self, run, c, width):
        if len(run) < 2:
            return
        points, depths = zip(*run)
        if max(depths) <= min(depths) * 1.003:
            self.canvas.drawPath(path(points), paint(c, width / depths[0]))
            return

        # Project both edges of the ribbon continuously. Separate round-capped
        # strokes would double the alpha at each join and make moving beads.
        directions = [(q - p) / abs(q - p) for p, q in pairwise(points)]
        edges = []
        for i, (p, z) in enumerate(run):
            tangent = directions[max(0, i - 1)] + directions[min(i, len(directions) - 1)]
            tangent = tangent / abs(tangent) if abs(tangent) > 1e-5 else directions[i]
            edges.append(1j * tangent * (width * 0.5 / z))
        left = [p + d for p, d in zip(points, edges)]
        right = [p - d for p, d in zip(points, edges)]
        outline = path(left)
        # Rounded ends for long strokes. Grazing angles foreshorten the cap.
        for i in (-1, 0):
            p, d = points[i], edges[i]
            if i == 0:
                d = -d
                for v in reversed(right):
                    outline.lineTo(v.real, v.imag)
            k = -1j * d * min(1, abs(points[i] - points[-1 - i]) / (abs(d) * 4))
            for a, b in ((p + d + k, p + k), (p - d + k, p - d)):
                outline.conicTo(a.real, a.imag, b.real, b.imag, 0.70710678)
        outline.close()
        self.canvas.drawPath(outline, paint(c))

    def draw_line(self, geo, c, straight):
        if not c[3]:
            return
        if straight:
            self.stroke(zip(geo.points, geo.depths), c, STROKE)
            return
        if geo.left == geo.right:
            return
        if geo.circle:
            # A 90 or 120 degree step turns a full arc into a square or triangle.
            arc = abs(geo.sweep)
            if not arc or geo.depth < 0.003:
                return
            step = max(geo.step, arc / 1440)
            count = ceil(arc / step - 1e-7)
            samples = (geo.project(min(1, i * step / arc)) for i in range(count + 1))
        else:
            count = 1 if geo.count == 1 and geo.depths[0] == geo.depths[1] else 16 * geo.count
            samples = (geo.project(mix(geo.left, geo.right, i / count)) for i in range(count + 1))
        self.stroke(samples, c, STROKE)

    def short_body(self, geo, u, height, c):
        # A short note is a 16-point section of the judgment curve, offset
        # along its normals. Circle width is defined by the chord at radius R.
        if geo.circle:
            half = asin(min(1, 110 / max(0.001, abs(geo.radius)))) / max(0.001, abs(geo.sweep))
        else:
            length = geo.length
            half = 100 / max(1, length)
        a, b = max(0, u - half), min(1, u + half)
        self.stroke((geo.project(mix(a, b, i / 15), height) for i in range(16)), c, STROKE)

    def draw_note(self, note, geo, beat):
        # A collapsed arc has no short-note span. Its center marker must
        # disappear with the stroke, even while the parent line is transparent.
        if not note.long and geo.circle and not geo.sweep:
            return
        c = color(note.raw.get("colors"), beat)
        if not c[3]:
            return
        curve = note.raw["horizon_positions"]
        distance = note.scroll.distance
        base = distance(beat, note.spawn)
        scale = self.speed * 100
        start = max(beat, note.head)
        if note.long and note.end > start:
            count = max(4, min(100, ceil((note.end - start) * 24)))
            samples = [mix(start, note.end, i / count) for i in range(count + 1)]
            # Retain sharp direction changes even at fractional subdivision beats.
            samples.extend(k["beat"] for k in curve if start < k.get("beat", 0) < note.end)
            points = []
            for t in sorted(samples):
                u = value(curve, t, "position")
                points.append(geo.project(u, (distance(t, note.spawn) - base) * scale))
            self.stroke(points, c, STROKE)
        u = value(curve, start if note.long else beat, "position")
        height = (distance(start, note.spawn) - base) * scale
        p, z = geo.project(u, height)
        if not note.long:
            self.short_body(geo, u, height, c)
        if z < 0.003:
            return
        if not note.slide:
            multi = self.chart.chords[note.chord_key] > 1
            self.dots.append((p, z, multi, c[3]))

    def holding_effect(self, note, geo, beat, seconds):
        start = self.chart.clock.seconds(note.head)
        curve = note.raw["horizon_positions"]
        u = value(curve, beat, "position")
        pos, z = geo.project(u)
        if z < 0.003:
            return

        def trail(birth):
            event_beat = self.chart.clock.beat(start + birth)
            origin = Geometry(self.chart.lines[note.line], event_beat, self.focal)
            return origin.position(value(curve, event_beat, "position"))

        particles(
            self.canvas,
            pos,
            seconds - start,
            note.head + value(curve, note.head, "position"),
            self.field_height / 1125,
            trail,
        )

    def effects(self, seconds, combo):
        chart = self.chart
        for when, note, hit in chart.events[bisect_right(chart.hits, seconds - 1.1) : combo]:
            # Interior drag ticks score without starting another blue hit ring.
            if note.kind == "Drags" and hit not in (note.head, note.end):
                continue
            u = value(note.raw["horizon_positions"], hit, "position")
            pos = Geometry(chart.lines[note.line], hit, self.focal).position(u)
            perfect(self.canvas, pos, seconds - when, hit + u, self.field_height / 1125)

    def frame(self, seconds, duration):
        chart = self.chart
        beat = chart.clock.beat(seconds)
        ctrl = chart.global_control
        self.bg = color(ctrl.get("background_colors"), beat, PAPER, True)
        self.bg = (*self.bg[:3], 1)
        default = (24, 27, 30, 1) if sum(self.bg[:3]) > 360 else (255, 255, 255, 1)
        fg = color(ctrl.get("front_colors"), beat, default, True, hud=True)
        self.canvas.drawColor(ink(self.bg), skia.BlendMode.kSrc)
        post = ctrl.get("post_process_parameters", [])
        brightness, saturation, contrast = [
            value(post, beat, k) / 100 for k in ("brightness", "saturation", "contrast")
        ]
        geometries = {}
        layers = []
        for i, line in enumerate(chart.lines):
            if line.get("start_beat", 0) <= beat <= line["end_beat"]:
                c = color(line["Colors"], beat)
                if c[3]:
                    geometries[i] = Geometry(line, beat, self.focal)
                    layers.append((geometries[i], c, i >= chart.flip_start))
        notes = []
        for note in chart.bins.get(int(seconds), ()):
            if note.spawn <= beat < note.end:
                if note.line not in geometries:
                    geometries[note.line] = Geometry(chart.lines[note.line], beat, self.focal)
                notes.append((note, geometries[note.line]))

        # Wide projected bands form the backdrop. Keep gameplay lines and
        # note heads legible over the burst and continuous hold effects.
        foreground = []
        for geo, c, straight in sorted(layers, key=lambda row: row[0].depth):
            if geo.depth > 0 and STROKE / geo.depth > self.field_height / 5:
                self.draw_line(geo, c, straight)
            else:
                foreground.append((geo, c, straight))
        combo = bisect_right(chart.hits, seconds)
        self.effects(seconds, combo)
        for note, geo in notes:
            if note.long and beat >= note.head and note.triggers:
                self.holding_effect(note, geo, beat, seconds)
        for geo, c, straight in foreground:
            self.draw_line(geo, c, straight)
        self.dots = []
        for note, geo in notes:
            self.draw_note(note, geo, beat)
        # Dot instances sit above connected bodies and retain a dark outline
        # independently of the animated emissive color of the note.
        for p, z, multi, alpha in self.dots:
            self.canvas.drawCircle(p.real, p.imag, 29 / z, paint((0, 0, 0, alpha)))
            self.canvas.drawCircle(
                p.real, p.imag, 19.5 / z, paint((0 if multi else 166, 166, 166, alpha))
            )
        for item in chart.texts:
            age = beat - item.get("start_beat", 0)
            left = item["end_beat"] - beat
            if min(age, left) >= 0:
                opacity = min(
                    1,
                    age / max(0.001, item.get("in_beat", 0)),
                    left / max(0.001, item.get("out_beat", 0)),
                )
                pos = point(item.get("text_position", {}))
                self.canvas.save()
                self.canvas.translate(pos.real, pos.imag)
                self.canvas.rotate(item.get("text_rotation", 0))
                text(
                    self.canvas,
                    item["text_content"],
                    0,
                    0,
                    26 * item.get("text_scale", 1),
                    (*rgb(item.get("text_color", "")), opacity),
                )
                self.canvas.restore()
        (self.gpu or pipeline(self.width, self.height)).process(
            self.hdr, (1 + brightness, 1 + saturation, 1 + contrast), self.pixels
        )
        if self.hud:
            overlay(
                self.ui,
                chart,
                combo,
                self.combo_animation.scale(combo, seconds),
                seconds / duration,
                fg,
                self.field_height,
            )
        return self.pixels
