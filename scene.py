"""PlayingCanvas, Perfect animation and deterministic sampling of the particle prefabs."""

import json
from bisect import bisect_right
from functools import lru_cache
from math import cos, floor, pi, sin, tan

import skia

from chart import DATA
from motion import mix

ASSETS = DATA / "scene"
SCENE = json.loads((ASSETS / "scene.json").read_text(encoding="utf-8"))
LAYOUT = SCENE["layout"]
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


def overlay(canvas, chart, combo, seconds, progress, fg, field_height=1125):
    canvas.save()
    canvas.scale(2000 / 1920, 2000 / 1920)
    canvas.translate(-960, field_height * 0.48)
    pause = LAYOUT["PauseButton"]
    sprite(canvas, "pause", pause["x"] + pause["w"] / 2, pause["y"], pause["w"], pause["h"], fg)

    def label(name, string, scale=1):
        box = LAYOUT[name]
        align = box["align"]
        x = box["x"] + {1: 0, 2: 960, 4: 1920}[align]
        y = box["y"] + (box["h"] - box["size"]) / 2 if box["vertical"] == 256 else box["y"]
        return text(canvas, string, x, y, box["size"], fg, align, box["font"] == 112, scale)

    label("MusicNameText", chart.track.title)
    label("ComposerNameText", chart.track.artist)
    label("ScoreText", f"{chart.score(combo):07d}")
    w = label("AccText", "100.00%" if combo else "0.00%")
    acc = LAYOUT["AccText"]
    text(canvas, "ACC", 1920 + acc["x"] - w - 12, acc["y"] - 3, 20, fg, 4)
    label("ComboTitle", LAYOUT["ComboTitle"]["text"])
    age = seconds - chart.hits[combo - 1] if combo else 1
    # ComboCounter scales to 1.5 over 100 ms and settles over 300 ms.
    scale = (
        1 + 0.5 * (1 - (1 - age / 0.1) ** 3)
        if age < 0.1
        else 1 + 0.5 * max(0, 1 - (age - 0.1) / 0.3) ** 3
    )
    label("ComboText", str(combo), scale)
    for i, side in enumerate(("Left", "Right")):
        box = LAYOUT["ProgressSlide" + side]
        width, h = box["w"], box["h"]
        x, y = 960 + box["x"] - width / 2, box["y"] - h / 2
        for fraction, opacity in ((1, 0.35), (min(1, max(0, progress * 2 - i)), 0.8)):
            if fraction:
                canvas.drawRoundRect(
                    skia.Rect.MakeXYWH(x, y, width * fraction, h),
                    h / 2,
                    h / 2,
                    paint((255, 255, 255, opacity * fg[3])),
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


def particles(canvas, pos, age, seed, holding, scale=1):
    for j, p in enumerate(SCENE["particles"]):
        if bool(p["count"]) == holding:
            continue
        if holding:
            indices = range(
                max(0, floor((age - p["life"]) * p["rate"]) + 1), floor(age * p["rate"]) + 1
            )
        else:
            indices = range(p["count"])
        for i in indices:
            t = (age - i / p["rate"] if holding else age) / p["life"]
            if t < 0 or t >= 1:
                continue
            # Stable sample directions avoid particle flicker when seeking out of order.
            angle = seed * 17.31 + i * 2.4 + j * 4.1
            radius = scale * (80 if holding else 178) * (1 - (1 - t) ** 3)
            size = scale * WORLD * p["size"] * sample(p["sizes"], t)
            if size <= 0:
                continue
            alpha = gradient(p["alpha"], t)[0]
            c = tuple(round(255 * min(1, max(0, v))) for v in gradient(p["colors"], t)) + (alpha,)
            canvas.save()
            canvas.translate(pos.real + radius * cos(angle), pos.imag + radius * sin(angle))
            canvas.rotate(angle * 180 / pi + 180 * t)
            sprite(canvas, p["name"], 0, 0, size, size, c)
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
    particles(canvas, pos, age, seed, False, scale)
