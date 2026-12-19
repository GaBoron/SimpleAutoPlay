"""PlayingCanvas, Perfect animation and deterministic sampling of the particle prefabs."""

import json
from bisect import bisect_right
from functools import lru_cache
from math import ceil, cos, degrees, exp, floor, hypot, pi, radians, sin, sqrt, tan

import numpy as np
import skia

from simple_autoplay.paths import DATA

from .motion import mix

ASSETS = DATA / "scene"
SCENE = json.loads((ASSETS / "scene.json").read_text(encoding="utf-8"))
LAYOUT = SCENE["layout"]
HIT_LIFE = 1.0
HOLD_TAIL = max((p["life"] for p in SCENE["particles"] if p["rate"]), default=0)
# Perspective camera at a depth of 10 with a vertical field of view of 60 degrees.
WORLD = 1125 / (20 * tan(pi / 6))
SAMPLE = skia.SamplingOptions(skia.FilterMode.kLinear)


def ink(c, opacity=1):
    r, g, b, a = c
    return skia.Color4f(r / 255, g / 255, b / 255, max(0, min(1, a * opacity)))


def paint(c, width=0, opacity=1):
    pen = skia.Paint(AntiAlias=True)
    pen.setColor4f(ink(c, opacity))
    if width:
        pen.setStyle(skia.Paint.kStroke_Style)
        pen.setStrokeWidth(width)
        pen.setStrokeCap(skia.Paint.kRound_Cap)
        pen.setStrokeJoin(skia.Paint.kRound_Join)
    return pen


@lru_cache(maxsize=6)
def image(name):
    return skia.Image.open(str(ASSETS / (name + ".png")))


def sprite(canvas, name, x, y, w, h, c):
    pen = skia.Paint(AntiAlias=True)
    pen.setColorFilter(skia.ColorFilters.Blend(int(ink(c)), skia.BlendMode.kSrcIn))
    canvas.drawImageRect(image(name), skia.Rect.MakeXYWH(x - w / 2, y - h / 2, w, h), SAMPLE, pen)


@lru_cache(maxsize=6)
def face(family, bold):
    weight = "Bold" if bold else "Regular"
    return skia.Typeface.MakeFromFile(str(ASSETS / f"{family}-{weight}.font"))


@lru_cache(maxsize=2048)
def runs(text, size, bold):
    fonts = [
        skia.Font(face(f, bold), size) for f in ("Comfortaa", "SourceHanSansCN", "SourceHanSansJP")
    ]
    parts = []
    for ch in text:
        font = next((f for f in fonts if f.unicharToGlyph(ord(ch))), fonts[0])
        if parts and parts[-1][0] == font:
            parts[-1][1] += ch
        else:
            parts.append([font, ch])
    return [(f, s, f.measureText(s)) for f, s in parts]


def text(canvas, s, x, y, size, c, align=2, bold=False, scale=1):
    chunks = runs(s, size, bold)
    w = sum(item[2] for item in chunks)
    left = {1: 0, 2: -w / 2, 4: -w}[align]
    canvas.save()
    canvas.translate(x, y)
    canvas.scale(scale, -scale)
    for font, part, width in chunks:
        canvas.drawString(part, left, size * 0.35, font, paint(c))
        left += width
    canvas.restore()
    return w


@lru_cache(maxsize=128)
def chart_text_lines(content, size, x, field_width=2000):
    """Reserve the play canvas margins on both sides of the text anchor."""
    available = max(240, field_width - 160 - 2 * abs(x))
    lines = []
    for paragraph in content.split("\n"):
        remaining = paragraph.rstrip("\r")
        while sum(w for _, _, w in runs(remaining, size, False)) > available:
            low, high = 1, len(remaining)
            while high - low > 1:
                mid = (low + high) // 2
                if sum(w for _, _, w in runs(remaining[:mid], size, False)) <= available:
                    low = mid
                else:
                    high = mid
            # Prefer word boundaries for Latin text. CJK can break between glyphs.
            space = remaining.rfind(" ", 1, low + 1)
            split = space if space > 0 and remaining[:low].isascii() else low
            lines.append(remaining[:split])
            remaining = remaining[split:].lstrip()
        lines.append(remaining)
    return tuple(lines)


class ComboAnimation:
    """Restart the scale tween at its current value, even after a random seek."""

    def __init__(self, hits):
        self.hits = hits
        self.starts = []
        for i, now in enumerate(hits):
            self.starts.append(self.scale(i, now))

    def scale(self, combo, seconds):
        if not combo:
            return 1.0
        age = seconds - self.hits[combo - 1]
        if age < 0.1:
            start = self.starts[combo - 1]
            return mix(start, 1.5, 1 - 2 ** (-100 * max(0, age)))
        if age < 0.4:
            return 1 + 0.5 * 2 ** (-10 * (age - 0.1) / 0.3)
        return 1.0


def overlay(canvas, chart, combo, scale, progress, fg, field_height=1125, field_width=2000):
    canvas.save()
    canvas.scale(2000 / 1920, 2000 / 1920)
    width_ui = field_width * 1920 / 2000
    canvas.translate(-width_ui / 2, field_height * 0.48)
    pause = LAYOUT["PauseButton"]
    sprite(canvas, "pause", pause["x"] + pause["w"] / 2, pause["y"], pause["w"], pause["h"], fg)

    def label(name, string, scale=1):
        box = LAYOUT[name]
        align = box["align"]
        x = box["x"] + {1: 0, 2: width_ui / 2, 4: width_ui}[align]
        y = box["y"] + (box["h"] - box["size"]) / 2 if box["vertical"] == 256 else box["y"]
        return text(canvas, string, x, y, box["size"], fg, align, box["font"] == 112, scale)

    label("MusicNameText", chart.track.title)
    label("ComposerNameText", chart.track.artist)
    label("ScoreText", f"{chart.score(combo):07d}")
    # With no judgments yet the game reports full accuracy.
    w = label("AccText", "100.00%")
    acc = LAYOUT["AccText"]
    text(canvas, "ACC", width_ui + acc["x"] - w - 12, acc["y"] - 3, 20, fg, 4)
    label("ComboTitle", "Autoplay")
    label("ComboText", str(combo), scale)
    for i, side in enumerate(("Left", "Right")):
        box = LAYOUT["ProgressSlide" + side]
        width, h = box["w"], box["h"]
        x, y = width_ui / 2 + box["x"] - width / 2, box["y"] - h / 2
        # Autoplay enters the All Perfect state before the first hit.
        fill = (255, 0.92 * 255, 0.47 * 255, 0.7)
        for fraction, tint in (
            (1, (255, 255, 255, 42 / 255)),
            (min(1, max(0, progress * 2 - i)), fill),
        ):
            if fraction:
                canvas.drawRoundRect(
                    skia.Rect.MakeXYWH(x, y, width * fraction, h),
                    h / 2,
                    h / 2,
                    paint(tint, opacity=fg[3]),
                )
    canvas.restore()


def sample(keys, t):
    """Evaluate unweighted Unity AnimationCurve keys with tangent slopes per second."""
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    index = bisect_right(keys, t, key=lambda k: k[0])
    a, b = keys[index - 1 : index + 1]
    dt = b[0] - a[0]
    u = (t - a[0]) / dt
    return mix(a[1], b[1], u * u * (3 - 2 * u)) + dt * u * (1 - u) * ((1 - u) * a[3] - u * b[2])


def gradient(keys, t):
    i = bisect_right(keys, t, key=lambda k: k[0])
    if not i or i == len(keys):
        return keys[0 if not i else -1][1:]
    a, b = keys[i - 1 : i + 1]
    return [mix(x, y, (t - a[0]) / (b[0] - a[0])) for x, y in zip(a[1:], b[1:])]


@lru_cache(maxsize=8)
def particle_mask(name):
    # Keep the texture's coverage separate from the HDR material color.
    pixels = image(name).toarray(colorType=skia.ColorType.kRGBA_8888_ColorType)
    alpha = np.ascontiguousarray(pixels[:, :, 3])
    return skia.Image.fromarray(alpha, colorType=skia.ColorType.kAlpha_8_ColorType)


def emissions(system, age, stop=None):
    """Yield emission times and normalized ages, independent of playback history."""
    elapsed = age - system["delay"]
    life = system["life"]
    if elapsed < 0:
        return
    if system["count"]:
        if elapsed < life:
            for i in range(system["count"]):
                yield i, system["delay"], elapsed / life
    else:
        rate = system["rate"]
        until = elapsed if stop is None else min(elapsed, stop - system["delay"])
        for i in range(max(1, floor((elapsed - life) * rate) + 1), floor(until * rate) + 1):
            yield i, system["delay"] + i / rate, (elapsed - i / rate) / life


SIMULATION_HZ = 60


@lru_cache(maxsize=1024)
def trajectory(index, phase):
    """Approximate Unity particle motion with a fixed step independent of export FPS."""
    system = SCENE["particles"][index]
    cfg = system["motion"]
    azimuth = phase + sin(phase * 9.1) * 0.48
    direction = complex(cos(azimuth), sin(azimuth))
    if cfg["cone"]:
        r = sqrt((1 + sin(phase * 5.6)) / 2)
        angle = radians(cfg["angle"]) * r
        xy, z = direction * (cfg["radius"] * r), 0
        lateral, axial = direction * sin(angle), cos(angle)
    else:
        axial = sin(phase * 5.6)
        lateral = direction * sqrt(max(0, 1 - axial * axial))
        xy, z = lateral * cfg["radius"], axial * cfg["radius"]
    velocity, vz = lateral * system["speed"], axial * system["speed"]
    path = [(xy, z)]
    steps = ceil(system["life"] * SIMULATION_HZ)
    dt = 1 / SIMULATION_HZ
    for i in range(steps):
        velocity -= 9.81j * cfg["gravity"] * dt
        speed = hypot(abs(velocity), vz)
        limited = speed
        if cfg["limit"] is not None and speed > cfg["limit"]:
            limited = mix(speed, cfg["limit"], cfg["dampen"])
        drag = cfg["drag"]
        if cfg["by_size"]:
            drag *= system["size"] * sample(system["sizes"], i / steps)
        if cfg["by_speed"]:
            drag *= limited
        factor = limited * exp(-drag * dt) / max(1e-9, speed)
        velocity *= factor
        vz *= factor
        xy += velocity * dt
        z += vz * dt
        path.append((xy, z))
    return path


def particle_transform(index, phase, age, center, scale):
    p = SCENE["particles"][index]
    if "motion" not in p:
        # Scene files extracted before the motion fields were available.
        span = 0.65 + 0.35 * cos(phase * 5.6)
        radius = scale * (205 if p["count"] else 250) * span * (1 - exp(-7 * age / p["life"]))
        angle = phase + sin(phase * 9.1) * 0.48
        return center + radius * complex(cos(angle), sin(angle)), 1, p["spin"] * sin(phase * 8.9)
    points = trajectory(index, phase)
    frame = age * SIMULATION_HZ
    i = min(max(0, floor(frame)), len(points) - 2)
    (a, za), (b, zb) = points[i : i + 2]
    shift = mix(a, b, frame - i)
    depth = max(0.003, 1 + mix(za, zb, frame - i) / 10)
    spin = mix(p["motion"]["spin_min"], p["spin"], (1 + sin(phase * 8.9)) / 2)
    return (center + shift * scale * WORLD) / depth, depth, spin


def particles(canvas, pos, age, seed, scale, trail=None, *, stop=None):
    holding = trail is not None
    for j, p in enumerate(SCENE["particles"]):
        if bool(p["count"]) == holding:
            continue
        for i, birth, t in emissions(p, age, stop):
            size = scale * WORLD * p["size"] * sample(p["sizes"], t)
            alpha = gradient(p["alpha"], t)[0]
            if size <= 0 or alpha <= 0:
                continue
            # A zero velocity modifier keeps the pulse on the moving contact.
            # Only the fragments disperse from their individual spawn locations.
            center = pos
            rotation = 0
            if p["speed"]:
                if holding and p.get("motion", {}).get("world", True):
                    center = trail(birth)
                phase = seed * 17.31 + i * 2.4 + j * 4.1
                center, depth, spin = particle_transform(j, phase, age - birth, center, scale)
                size /= depth
                rotation = degrees(spin * (age - birth))
            color = tuple(255 * p["intensity"] * v for v in gradient(p["colors"], t))
            canvas.save()
            canvas.translate(center.real, center.imag)
            canvas.rotate(rotation)
            rect = skia.Rect.MakeXYWH(-size / 2, -size / 2, size, size)
            canvas.drawImageRect(particle_mask(p["name"]), rect, SAMPLE, paint((*color, alpha)))
            canvas.restore()


def perfect(canvas, pos, age, seed, scale=1):
    scales = SCENE["scales"]
    for name in ("Ring", "Center"):

        def channel(suffix, name=name):
            return sample(SCENE["curves"][name.lower() + suffix], age)

        radius = WORLD * scale * scales["HitEffect"] * scales[name] * channel("Radius") / 2
        fill = channel("FillRate")
        alpha = channel("Color.a")
        if radius <= 0 or alpha <= 0 or fill >= 1:
            continue
        c = tuple(round(255 * max(0, channel("Color." + k))) for k in "rgb") + (alpha,)
        width = radius * (1 - fill) if fill > 0 else 0
        canvas.drawCircle(pos.real, pos.imag, radius - width / 2, paint(c, width))
    particles(canvas, pos, age, seed, scale)
