"""Evaluate Simple keyframes and the local point and normal on each judgment line."""

from bisect import bisect_right
from cmath import rect
from functools import lru_cache
from math import asin, cos, pi, radians, sin, sqrt
from string import hexdigits

from .curves import JudgmentCurve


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
    if kind == 1:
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
    # The default branch in the player shares the InOutExpo transition.
    return ease(31, t)


def span(keys, beat):
    """The destination frame specifies the transition and optional starting value."""
    index = bisect_right(keys, beat, key=lambda p: p.get("beat", 0))
    if not index or index == len(keys):
        key = keys[0] if not index else keys[-1]
        return key, key, 0, ""
    left, right = keys[index - 1], keys[index]
    begin = left.get("beat", 0)
    t = ease(right.get("lerp_type", 0), (beat - begin) / (right.get("beat", 0) - begin))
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
    s = s.removeprefix("#")
    if len(s) != 6 or any(ch not in hexdigits for ch in s):
        return (0, 0, 0)
    x = int(s, 16)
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
# Main camera clip distances relative to the gameplay plane at 100 units.
NEAR = 0.3 / 100
FAR = 1000 / 100


def project_world(p, depth):
    return p / max(NEAR, depth), depth


def clipped_runs(samples):
    """Clip connected strokes in camera space before joining their projected edges."""
    run = []
    previous = None
    for p, z in samples:
        if previous is not None:
            q, w = previous
            if not (NEAR <= w <= FAR and NEAR <= z <= FAR):
                # Recover camera-space XY even for points behind the camera.
                for plane in (NEAR, FAR) if w < z else (FAR, NEAR):
                    if min(w, z) < plane < max(w, z):
                        xy = mix(q * max(NEAR, w), p * max(NEAR, z), (plane - w) / (z - w))
                        edge = xy / plane
                        if not run or abs(edge - run[-1][0]) > 1e-5:
                            run.append((edge, plane))
        if NEAR <= z <= FAR:
            if not run or abs(p - run[-1][0]) > 1e-5:
                run.append((p, z))
        elif run:
            if len(run) > 1:
                yield run
            run = []
        previous = p, z
    if len(run) > 1:
        yield run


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
            self.step = radians(max(0.5, value(line["Degrees"], beat, "delta_degree")))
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
        local_z = [mix(x.get("z", 0), y.get("z", 0), t) for x, y in zip(src, dst)]
        if line.get("is_loop"):
            local.append(local[0])
            local_z.append(local_z[0])
        self.points = [self.offset + anchor + (p - anchor) * rotation for p in local]
        self.depths = [self.depth + z / 100 for z in local_z]
        self.depth = sum(self.depths) / len(self.depths)
        self.curve = JudgmentCurve(local, local_z, self.points, self.depths, focal)

    def world_point(self, u):
        if not self.circle:
            return self.curve.point(u)
        angle = self.begin + self.sweep * u
        radial = complex(sin(angle) * self.ratio, cos(angle))
        return (self.offset + self.radius * radial) * self.depth, self.depth

    def line_samples(self):
        if self.circle:
            # Only whole angular steps are drawn, including on polygonal arcs.
            arc = abs(self.sweep)
            if not arc or not NEAR <= self.depth <= FAR:
                return
            count = int(arc / self.step + 1e-7)
            for i in range(count + 1):
                yield project_world(*self.world_point(i * self.step / arc))
        else:
            left, right = sorted((max(0, min(1, self.left)), max(0, min(1, self.right))))
            if right > left:
                for sample in self.curve.samples(left, right):
                    yield project_world(*sample)

    def travel(self, u, height, depth):
        if not height:
            return 0j, 0
        # The game samples the tangent one percent to each side of the contact.
        a, za = self.world_point(u - 0.01)
        b, zb = self.world_point(u + 0.01)
        tangent = b - a
        length = abs(tangent)
        if length < 1e-8:
            return 0j, 0
        normal = 1j * tangent / length
        # Rotate the travel normal around the local 3D tangent (Rodrigues).
        tilt = (zb - za) * self.focal / length
        distance = height * depth
        into = distance * self.sine / sqrt(1 + tilt * tilt)
        return normal * (distance * self.cosine + 1j * tilt * into), into / self.focal

    def note_world(self, u, height):
        p, z = self.world_point(u)
        shift, dz = self.travel(u, height, z)
        return p + shift, z + dz

    def short_span(self, u):
        if self.circle:
            if not self.sweep or self.radius < 0:
                return u, u, u
            half = asin(min(1, 110 / max(0.001, self.radius))) / abs(self.sweep)
        else:
            half = 100 / max(1, self.curve.length)
        left, right = max(0, min(1, u - half)), max(0, min(1, u + half))
        # Circle markers sit halfway along the visible arc after endpoint clipping.
        center = (left + right) / 2 if self.circle else u
        return left, center, right

    def short_note(self, u, height):
        """Return the marker and the translated 16-point body of a tap or slide."""
        left, center, right = self.short_span(u)
        p, z = self.world_point(center)
        # Both ends travel along the same normal, even on a sharply curved line.
        shift, dz = self.travel(u, height, z)

        def body():
            for i in range(16):
                q, depth = self.world_point(mix(left, right, i / 15))
                yield project_world(q + shift, depth + dz)

        return project_world(p + shift, z + dz), body()

    def project(self, u, height=0):
        return project_world(*self.note_world(u, height))

    def position(self, u, height=0):
        return self.project(u, height)[0]
