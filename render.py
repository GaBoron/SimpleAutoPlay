"""Offscreen rendering in the chart's 2000 by 1125 playfield."""

from bisect import bisect_right
from math import asin, ceil

import numpy as np
import skia

from motion import Geometry, color, mix, point, rgb, value
from postfx import pipeline
from scene import ink, overlay, paint, particles, perfect, text

PAPER = (229, 229, 229, 1)


def path(points):
    p = skia.Path()
    p.moveTo(points[0].real, points[0].imag)
    for z in points[1:]:
        p.lineTo(z.real, z.imag)
    return p


class Renderer:
    def __init__(self, chart, height, speed=1, hud=True):
        self.chart = chart
        self.height = height
        self.width = height * 16 // 9
        self.speed = speed
        self.hud = hud
        self.pixels = np.empty((height, self.width, 4), dtype=np.uint8)
        self.surface = skia.Surface(self.pixels, colorType=skia.ColorType.kBGRA_8888_ColorType)
        self.hdr = np.empty((height, self.width, 4), dtype=np.float16)
        self.world = skia.Surface(self.hdr, colorType=skia.ColorType.kRGBA_F16_ColorType)
        self.canvas = self.world.getCanvas()
        self.ui = self.surface.getCanvas()
        for canvas in (self.canvas, self.ui):
            canvas.translate(self.width / 2, height / 2)
            canvas.scale(height / 1125, -height / 1125)

    def stroke(self, samples, c, width):
        # A stroke has a world-space width. Split it at depth discontinuities
        # and clip segments behind the camera instead of connecting across it.
        run = []
        depth = 1
        for p, z in samples:
            if z < 0.003:
                if len(run) > 1:
                    self.canvas.drawPath(path(run), paint(c, width / depth))
                run = []
                continue
            if not run:
                depth = z
            elif abs(z - depth) > 0.12 * depth and len(run) > 1:
                self.canvas.drawPath(path(run), paint(c, width / depth))
                run = run[-1:]
                depth = z
            run.append(p)
        if len(run) > 1:
            self.canvas.drawPath(path(run), paint(c, width / depth))

    def draw_line(self, geo, c, straight):
        if not c[3]:
            return
        if straight:
            self.stroke(zip(geo.points, geo.depths), c, 3)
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
        self.stroke(samples, c, 3)

    def short_body(self, geo, u, height, c):
        # A short note is a 16-point section of the judgment curve, offset
        # along its normals. Circle width is defined by the chord at radius R.
        if geo.circle:
            half = asin(min(1, 110 / max(0.001, abs(geo.radius)))) / max(0.001, abs(geo.sweep))
        else:
            length = geo.length
            half = 100 / max(1, length)
        a, b = max(0, u - half), min(1, u + half)
        self.stroke((geo.project(mix(a, b, i / 15), height) for i in range(16)), c, 10)

    def draw_note(self, note, geo, beat, seconds):
        c = color(note.raw.get("colors"), beat)
        if not c[3]:
            return
        curve = note.raw["horizon_positions"]
        distance = note.scroll.distance
        base = distance(beat, note.spawn)
        scale = self.speed * 100
        start = max(beat, note.head)
        if note.long and note.end > start:
            count = max(4, min(100, ceil((note.end - start) * 8)))
            samples = [mix(start, note.end, i / count) for i in range(count + 1)]
            # Retain sharp direction changes even at fractional subdivision beats.
            samples.extend(k["beat"] for k in curve if start < k.get("beat", 0) < note.end)
            points = []
            for t in sorted(samples):
                u = value(curve, t, "position")
                points.append(geo.project(u, (distance(t, note.spawn) - base) * scale))
            self.stroke(points, c, 10)
        u = value(curve, start if note.long else beat, "position")
        height = (distance(start, note.spawn) - base) * scale
        p, z = geo.project(u, height)
        if not note.long:
            self.short_body(geo, u, height, c)
        if z < 0.003:
            return
        if note.long and beat >= note.head and note.triggers:
            particles(
                self.canvas, p, seconds - self.chart.clock.seconds(note.head), note.head, True
            )
        if not note.slide:
            multi = self.chart.chords[round(note.head, 4)] > 1
            self.canvas.drawCircle(p.real, p.imag, 16 / z, paint(c))
            self.canvas.drawCircle(
                p.real, p.imag, 10 / z, paint((0 if multi else 255, 255, 255, c[3]))
            )

    def effects(self, seconds, combo):
        chart = self.chart
        for when, note, hit in chart.events[bisect_right(chart.hits, seconds - 1) : combo]:
            u = value(note.raw["horizon_positions"], hit, "position")
            pos = Geometry(chart.lines[note.line], hit).position(u)
            perfect(self.canvas, pos, seconds - when, hit + u)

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
                    geometries[i] = Geometry(line, beat)
                    layers.append((geometries[i], c, i >= chart.flip_start))
        for geo, c, straight in sorted(layers, key=lambda row: -row[0].depth):
            self.draw_line(geo, c, straight)
        for note in chart.bins.get(int(seconds), ()):
            if note.spawn <= beat < note.end:
                if note.line not in geometries:
                    geometries[note.line] = Geometry(chart.lines[note.line], beat)
                self.draw_note(note, geometries[note.line], beat, seconds)
        combo = bisect_right(chart.hits, seconds)
        self.effects(seconds, combo)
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
        pipeline(self.width, self.height).process(
            self.hdr, (1 + brightness, 1 + saturation, 1 + contrast), self.pixels
        )
        if self.hud:
            overlay(self.ui, chart, combo, seconds, seconds / duration, fg)
        return self.pixels
