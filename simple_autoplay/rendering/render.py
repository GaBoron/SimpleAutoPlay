"""Offscreen rendering in a 2000-unit-wide playfield."""

from bisect import bisect_right
from itertools import pairwise
from math import sqrt

import numpy as np
import skia

from .long_notes import long_samples, note_position
from .motion import (
    FAR,
    NEAR,
    Geometry,
    aspect_ratio,
    clipped_runs,
    color,
    point,
    project_world,
    rgb,
    value,
)
from .postfx import pipeline
from .scene import (
    HIT_LIFE,
    HOLD_TAIL,
    ComboAnimation,
    chart_text_lines,
    ink,
    overlay,
    paint,
    particles,
    perfect,
    text,
)

ASPECTS = ("16:9", "16:10", "3:2", "4:3", "1:1")
STROKE = 20
PAPER = (229, 229, 229, 1)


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
        # Gameplay_LocalToScreen switches to height-based scaling at 2:1.
        self.field_height = 1125 if self.width >= 2 * height else 2000 * height / self.width
        self.field_width = self.width * self.field_height / height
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
            canvas.scale(height / self.field_height, -height / self.field_height)

    def close(self):
        if self.gpu:
            self.gpu.release_gpu()
            self.gpu = None

    def stroke(self, samples, c, width):
        for run in clipped_runs(samples):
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
            samples = (project_world(p * z, z) for p, z in zip(geo.points, geo.depths))
            self.stroke(samples, c, STROKE)
            return
        self.stroke(geo.line_samples(), c, STROKE)

    def draw_note(self, note, geo, beat):
        # A collapsed arc has no short-note span. Its center marker must
        # disappear with the stroke, even while the parent line is transparent.
        if not note.long and geo.circle and not geo.sweep:
            return
        c = color(note.raw.get("colors"), beat)
        if not c[3]:
            return
        distance = note.scroll.distance
        base = distance(beat, note.spawn)
        scale = self.speed * 100
        start = max(beat, note.head)
        if note.long and note.end > start:
            self.stroke(long_samples(note, geo, beat, scale, base), c, STROKE)
        u = note_position(note, beat)
        height = (distance(start, note.spawn) - base) * scale
        if note.long:
            p, z = geo.project(u, height)
        else:
            (p, z), samples = geo.short_note(u, height)
            self.stroke(samples, c, STROKE)
        if not NEAR <= z <= FAR:
            return
        if not note.slide:
            multi = self.chart.chords[note.chord_key] > 1
            self.dots.append((p, z, multi, c[3]))

    def holding_effect(self, note, geo, beat, seconds):
        start = self.chart.clock.seconds(note.head)
        u = note_position(note, beat)
        pos, z = geo.project(u)
        if not NEAR <= z <= FAR:
            return

        def trail(birth):
            event_beat = self.chart.clock.beat(start + birth)
            origin = Geometry(self.chart.lines[note.line], event_beat, self.focal)
            return origin.position(note_position(note, event_beat))

        particles(
            self.canvas,
            pos,
            seconds - start,
            note.head + note_position(note, note.head),
            self.field_height / 1125,
            trail,
            stop=self.chart.clock.seconds(note.end) - start,
        )

    def effects(self, seconds, combo):
        chart = self.chart
        start = bisect_right(chart.hits, seconds - max(HIT_LIFE, HOLD_TAIL))
        for when, note, hit in chart.events[start:combo]:
            # Interior drag ticks score without starting another blue hit ring.
            if note.kind == "Drags" and hit not in (note.head, note.end):
                continue
            u = note_position(note, hit)
            geo = Geometry(chart.lines[note.line], hit, self.focal)
            if not note.long and geo.circle:
                _, u, _ = geo.short_span(u)
            age = seconds - when
            if note.long and hit == note.end and age < HOLD_TAIL:
                self.holding_effect(note, geo, hit, seconds)
            pos, depth = geo.project(u)
            if age < HIT_LIFE and NEAR <= depth <= FAR:
                perfect(self.canvas, pos, age, hit + u, self.field_height / 1125)

    def draw_text(self, item, seconds):
        # OutputTextRenderJob compares these *_beat fields to song time in seconds.
        age = seconds - item.get("start_beat", 0)
        left = item["end_beat"] - seconds
        if min(age, left) < 0:
            return
        fade_in, fade_out = item.get("in_beat", 0), item.get("out_beat", 0)
        opacity = age / fade_in if age < fade_in else 1
        if left < fade_out:
            opacity = left / fade_out
        pos = point(item.get("text_position", {}))
        size = 36 * item.get("text_scale", 1)
        if size <= 0:
            return
        lines = chart_text_lines(item["text_content"], size, pos.real, self.field_width)
        tint = (*rgb(item.get("text_color", "")), opacity)
        self.ui.save()
        self.ui.translate(pos.real, pos.imag)
        self.ui.rotate(item.get("text_rotation", 0))
        for i, line in enumerate(lines):
            y = ((len(lines) - 1) / 2 - i) * size * 1.2
            text(self.ui, line, 0, y, size, tint)
        self.ui.restore()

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
            if (
                note.long
                and note.triggers
                and note.head <= beat
                and seconds < chart.clock.seconds(note.end)
            ):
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
        (self.gpu or pipeline(self.width, self.height)).process(
            self.hdr, (1 + brightness, 1 + saturation, 1 + contrast), self.pixels
        )
        # TextCanvas is a screen overlay independent of PlayingCanvas and HDR.
        for item in chart.texts:
            self.draw_text(item, seconds)
        if self.hud:
            overlay(
                self.ui,
                chart,
                combo,
                self.combo_animation.scale(combo, seconds),
                seconds / duration,
                fg,
                self.field_height,
                self.field_width,
            )
        return self.pixels
