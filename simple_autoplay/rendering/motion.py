"""Evaluate Simple keyframes and the local point and normal on each judgment line."""

from bisect import bisect_right
from cmath import rect
from functools import lru_cache
from math import cos, pi, radians, sin, sqrt


def aspect_ratio(text):
    try:
        w, h = map(int, text.strip().replace("：", ":").split(":"))
    except ValueError:
        raise ValueError("请按宽:高输入画幅，例如 16:9") from None
    if h <= 0 or not h <= w <= 3 * h:
        raise ValueError("画幅应在 1:1 到 3:1 之间")
    return w / h


def bounce(t):
    if t < 1 / 2.75:
        return 7.5625 * t * t
    if t < 2 / 2.75:
        return 7.5625 * (t - 1.5 / 2.75) ** 2 + 0.75
    if t < 2.5 / 2.75:
        return 7.5625 * (t - 2.25 / 2.75) ** 2 + 0.9375
    return 7.5625 * (t - 2.625 / 2.75) ** 2 + 0.984375


def ease(kind, t):
    if kind == 0:
        return 0
    if kind == 32:
        return 1
    if kind == 1 or t <= 0 or t >= 1:
        return t
    if kind == 2:
        return sin(pi * t / 2)
    if kind == 3:
        return 1 - cos(pi * t / 2)
    if kind == 6:
        return (1 - cos(pi * t)) / 2
    if kind in (7, 12, 13, 30):
        power = {7: 2, 12: 3, 13: 4, 30: 5}[kind]
        return (2 * t) ** power / 2 if t < 0.5 else 1 - (2 - 2 * t) ** power / 2
    if kind in (4, 5, 8, 9, 10, 11, 14, 15):
        power = {4: 2, 8: 3, 10: 4, 14: 5}[kind & ~1]
        return t**power if kind % 2 else 1 - (1 - t) ** power
    if kind in (22, 23, 28, 29, 31):
        out = {22: 18, 23: 20, 28: 26, 29: 24, 31: 16}[kind]
        return ease(out + 1, 2 * t) / 2 if t < 0.5 else 0.5 + ease(out, 2 * t - 1) / 2
    if kind in (17, 19, 21, 25, 27):
        return 1 - ease(kind - 1, 1 - t)
    if kind == 16:
        return 1 - 2 ** (-10 * t)
    if kind == 18:
        return sqrt(1 - (t - 1) ** 2)
    if kind == 20:
        return 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2
    if kind == 24:
        return 1 + 2 ** (-10 * t) * sin((10 * t - 0.75) * 2 * pi / 3)
    if kind == 26:
        return bounce(t)
    return t


def span(keys, beat):
    """The destination frame specifies the transition and optional starting value."""
    index = bisect_right(keys, beat, key=lambda p: p.get("beat", 0))
    if not index or index == len(keys):
        key = keys[0] if not index else keys[-1]
        return key, key, 0, ""
    left, right = keys[index - 1], keys[index]
    begin = left.get("beat", 0)
    t = ease(right.get("lerp_type", 0), (beat - begin) / (right["beat"] - begin))
    if right.get("is_start_state_available"):
        return right, right, t, "start_"
    return left, right, t, ""


def mix(a, b, t):
    return a + (b - a) * t


def value(keys, beat, name, default=0):
    if not keys:
        return default
    a, b, t, prefix = span(keys, beat)
    return mix(a.get(prefix + name, 0), b.get(name, 0), t)


def point(p):
    return complex(p.get("x", 0), p.get("y", 0))


def vector(keys, beat, name):
    a, b, t, prefix = span(keys, beat)
    return mix(point(a.get(prefix + name, {})), point(b.get(name, {})), t)


@lru_cache(maxsize=2048)
def rgb(s):
    try:
        x = int(s.strip().lstrip("#"), 16)
    except ValueError:
        x = 0
    return (x >> 16 & 255, x >> 8 & 255, x & 255)


@lru_cache(maxsize=256)
def linear(x):
    v = x / 255
    return 255 * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)


def color(keys, beat, fallback=(0, 0, 0, 1), background=False, hud=False):
    if not keys:
        if hud:
            return fallback
        return (*map(linear, fallback[:3]), fallback[3])
    a, b, t, prefix = span(keys, beat)
    c1, c2 = rgb(a.get(prefix + "color", "")), rgb(b.get("color", ""))
    alpha = mix(a.get(prefix + "alpha", 0), b.get("alpha", 0), t)
    glow = 1 if background else mix(a.get(prefix + "intensity", 0), b.get("intensity", 0), t)
    # The keyframes interpolate RGB before the camera clear color is linearized.
    # ColorDraw receives the material RGB and intensity as separate shader inputs.
    channels = (max(0, mix(x, y, t)) for x, y in zip(c1, c2))
    if background and not hud:
        channels = map(linear, channels)
    return (
        *(v * glow for v in channels),
        max(0, min(1, alpha)),
    )


# Camera focal distance in the 2000 x 1125 chart coordinate space.
FOCAL = 1125 * sqrt(3) / 2


def cubic(values, i, t):
    """Extrapolate the outer controls to keep a straight spline at constant speed."""
    p, q = values[i : i + 2]
    if len(values) == 2:
        return mix(p, q, t), q - p
    m = (q - values[i - 1]) / 2 if i else q - p
    n = (values[i + 2] - p) / 2 if i + 2 < len(values) else q - p
    a = 2 * (p - q) + m + n
    b = 3 * (q - p) - 2 * m - n
    return ((a * t + b) * t + m) * t + p, (3 * a * t + 2 * b) * t + m


class Geometry:
    def __init__(self, line, beat, focal=FOCAL):
        self.focal = focal
        self.offset = vector(line["Offsets"], beat, "offset")
        a, b, t, prefix = span(line["Offsets"], beat)
        z = mix(a.get(prefix + "offset", {}).get("z", 0), b.get("offset", {}).get("z", 0), t)
        self.depth = 1 + z / 100
        flip = radians(value(line.get("NoteFlips"), beat, "flip_degree"))
        self.cosine, self.sine = cos(flip), sin(flip)
        self.circle = "Shapes" in line
        if self.circle:
            self.radius = value(line["Shapes"], beat, "radius")
            self.ratio = value(line["Shapes"], beat, "rate")
            self.begin = radians(value(line["Degrees"], beat, "begin_degree"))
            self.sweep = radians(value(line["Degrees"], beat, "end_degree")) - self.begin
            self.step = radians(abs(value(line["Degrees"], beat, "delta_degree")) or 1)
            self.left, self.right = 0, 1
            return
        self.left = value(line["Ranges"], beat, "left_range")
        self.right = value(line["Ranges"], beat, "right_range")
        scale = value(line["Scales"], beat, "sscale", 1)
        rotation = rect(scale, -radians(value(line["Rotations"], beat, "angle")))
        anchor = vector(line["Rotations"], beat, "anchor")
        a, b, t, prefix = span(line["ControlPoints"], beat)
        src, dst = a.get(prefix + "points", a["points"]), b["points"]
        local = [mix(point(x), point(y), t) for x, y in zip(src, dst)]
        self.depths = [
            self.depth + mix(x.get("z", 0), y.get("z", 0), t) / 100 for x, y in zip(src, dst)
        ]
        if line.get("is_loop"):
            local.append(local[0])
            self.depths.append(self.depths[0])
        # Measure progress before the line transform so short notes scale with the line.
        self.count = len(local) - 1
        self.distances = [0]
        for i in range(self.count):
            self.distances.append(self.distances[-1] + abs(local[i + 1] - local[i]))
        self.local_length = self.distances[-1]
        self.points = [self.offset + anchor + (p - anchor) * rotation for p in local]
        # Authored XY is already in screen space. Unproject it before interpolation,
        # so differing Z values bend the curve without shifting its endpoints.
        self.world = [p * d for p, d in zip(self.points, self.depths)]
        self.depth = sum(self.depths) / len(self.depths)

    def project(self, u, height=0):
        u = min(1, max(0, u))
        if self.circle:
            angle = self.begin + self.sweep * u
            radial = complex(sin(angle) * self.ratio, cos(angle))
            tangent = complex(cos(angle) * self.ratio, -sin(angle))
            if self.sweep < 0:
                tangent = -tangent
            normal = 1j * tangent / (abs(tangent) or 1)
            depth = self.depth
            p = (self.offset + self.radius * radial) * depth
            tilt = 0
        else:
            distance = u * self.local_length
            i = min(bisect_right(self.distances, distance) - 1, self.count - 1)
            t = (distance - self.distances[i]) / max(
                0.000001, self.distances[i + 1] - self.distances[i]
            )
            p, tangent = cubic(self.world, i, t)
            depth, dz = cubic(self.depths, i, t)
            normal = 1j * tangent / (abs(tangent) or 1)
            tilt = dz * self.focal / max(0.00001, abs(tangent))
        if height:
            # Rotate the travel normal around the local 3D tangent (Rodrigues).
            d = height * depth
            into = d * self.sine / sqrt(1 + tilt * tilt)
            p += normal * (d * self.cosine + 1j * tilt * into)
            depth += into / self.focal
        return p / max(0.003, depth), depth

    def position(self, u, height=0):
        return self.project(u, height)[0]
