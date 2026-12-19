"""Catmull–Rom paths in chart space and camera space."""

from bisect import bisect_right
from math import ceil, floor, hypot


def coefficients(values, i):
    """Cubic coefficients with the first and last controls repeated at the ends."""
    p, q = values[i : i + 2]
    m = (q - values[max(0, i - 1)]) * 0.5
    n = (values[min(i + 2, len(values) - 1)] - p) * 0.5
    return 2 * (p - q) + m + n, 3 * (q - p) - 2 * m - n, m, p


def evaluate(coeffs, t):
    a, b, c, d = coeffs
    return ((a * t + b) * t + c) * t + d


class Segment:
    """A cubic whose Z coordinates use the same distance unit as XY."""

    __slots__ = ("length", "xy", "z")

    def __init__(self, points, depths, i):
        self.xy = coefficients(points, i)
        self.z = coefficients(depths, i)
        self.length = self.arc(1)

    def point(self, t):
        return evaluate(self.xy, t), evaluate(self.z, t)

    def speed(self, t):
        a, b, c, _ = self.xy
        d, e, f, _ = self.z
        return hypot(abs((3 * a * t + 2 * b) * t + c), (3 * d * t + 2 * e) * t + f)

    def arc(self, t):
        # Five-point Gauss–Legendre quadrature of the tangent magnitude on [0, t].
        mid = t * 0.5
        a, b = mid * 0.5384693101, mid * 0.9061798459
        speed = self.speed
        return mid * (
            0.5688888889 * speed(mid)
            + 0.4786286705 * (speed(mid - a) + speed(mid + a))
            + 0.2369268851 * (speed(mid - b) + speed(mid + b))
        )

    def at_distance(self, fraction):
        if fraction <= 0 or fraction >= 1 or self.length < 1e-8:
            return self.point(fraction)
        # Invert arc length for note placement. Bracket each Newton step to
        # keep a cusp or repeated control from sending the note off the path.
        target = self.length * fraction
        low, high, t = 0.0, 1.0, fraction
        for _ in range(4):
            error = self.arc(t) - target
            if abs(error) <= self.length * 1e-7:
                break
            if error > 0:
                high = t
            else:
                low = t
            slope = self.speed(t)
            t = t - error / slope if slope > 1e-8 else low
            if not low < t < high:
                t = (low + high) * 0.5
        return self.point(t)


class JudgmentCurve:
    """Allocate progress by local length, then evaluate the transformed path."""

    def __init__(self, local, local_z, points, depths, focal):
        self.focal = focal
        self.start = points[0] * depths[0], depths[0]
        self.end = points[-1] * depths[-1], depths[-1]
        self.segments = []
        self.distances = [0.0]
        # Most lines have evenly spaced controls and a single depth. Their
        # inverse arc-length parameterization is exactly a straight line.
        uniform = min(local_z) == max(local_z) and all(
            abs(a - 2 * b + c) < 1e-7 for a, b, c in zip(local, local[1:], local[2:])
        )
        if len(local) == 2 or uniform:
            self.length = hypot(abs(local[-1] - local[0]), local_z[-1] - local_z[0])
            return

        world = [p * z for p, z in zip(points, depths)]
        world_z = [z * focal for z in depths]
        for i in range(len(local) - 1):
            length = Segment(local, local_z, i).length
            if length > 1e-8:
                self.distances.append(self.distances[-1] + length)
                self.segments.append(Segment(world, world_z, i))
        self.length = self.distances[-1]

    def point(self, u):
        if u <= 0:
            return self.start
        if u >= 1:
            return self.end
        if not self.segments:
            p, z = self.start
            q, w = self.end
            return p + (q - p) * u, z + (w - z) * u
        distance = u * self.length
        i = min(len(self.segments) - 1, bisect_right(self.distances, distance) - 1)
        left, right = self.distances[i : i + 2]
        p, z = self.segments[i].at_distance((distance - left) / (right - left))
        return p, z / self.focal

    def samples(self, left, right):
        """Draw each segment at its native subdivisions, retaining range boundaries."""
        if not self.segments:
            yield self.point(left)
            yield self.point(right)
            return
        for i, segment in enumerate(self.segments):
            a, b = self.distances[i : i + 2]
            lo = max(0, (left * self.length - a) / (b - a))
            hi = min(1, (right * self.length - a) / (b - a))
            if hi <= lo:
                continue
            p, z = segment.point(lo)
            yield p, z / self.focal
            for j in range(floor(lo * 32) + 1, ceil(hi * 32)):
                p, z = segment.point(j / 32)
                yield p, z / self.focal
            p, z = segment.point(hi)
            yield p, z / self.focal
