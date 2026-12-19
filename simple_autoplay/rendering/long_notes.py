"""World-space hold paths and beat-based drag/hold motion."""

from bisect import bisect_right
from itertools import pairwise

from .curves import coefficients, evaluate
from .motion import ease, mix, project_world, value


def _beat(key):
    return key.get("beat", 0)


def _position(left, right, t):
    # Missing easing on a long-note interval means linear travel. Ordinary
    # keyframes (including short notes) use the same code for an instant cut.
    t = ease(right.get("lerp_type") or 1, t)
    return mix(left.get("position", 0), right.get("position", 0), t)


def note_position(note, beat):
    keys = note.raw["horizon_positions"]
    if not note.long:
        return value(keys, beat, "position")
    index = bisect_right(keys, beat, key=_beat)
    if not index:
        # InExpo and InElastic have nonzero initial values. The incoming
        # marker must use the same sample as the first vertex of the body.
        if len(keys) > 1 and _beat(keys[1]) > _beat(keys[0]):
            return _position(keys[0], keys[1], 0)
        return keys[0].get("position", 0)
    if index == len(keys):
        return keys[-1].get("position", 0)
    left, right = keys[index - 1], keys[index]
    return _position(left, right, (beat - _beat(left)) / (_beat(right) - _beat(left)))


def _interval_samples(keys, beat):
    """Sample each eased interval separately, preserving same-beat corners."""
    for left, right in pairwise(keys):
        a, b = _beat(left), _beat(right)
        if b <= beat:
            continue
        start = max(a, beat)
        count = max(1, int((b - start) * 32))
        for j in range(count):
            time = mix(start, b, j / count)
            u = left.get("position", 0) if a == b else _position(left, right, (time - a) / (b - a))
            yield time, u
    yield _beat(keys[-1]), keys[-1].get("position", 0)


def _spline(controls, progress):
    if len(controls) <= 2:
        yield from controls
        return
    xy, z = zip(*controls)
    for i in range(len(controls) - 1):
        planar, depth = coefficients(xy, i), coefficients(z, i)
        # Straighten the approaching span over its last quarter, just before
        # it is consumed and the next control becomes the moving head.
        blend = max(0, progress * 4 - 3) if i == 0 else 0
        steps = 31 if i == len(controls) - 2 else 32
        for j in range(32):
            t = j / steps
            p, d = evaluate(planar, t), evaluate(depth, t)
            if blend:
                p = mix(p, mix(xy[0], xy[1], t), blend)
                d = mix(d, mix(z[0], z[1], t), blend)
            yield p, d


def long_samples(note, geo, beat, scale, base):
    keys = note.raw["horizon_positions"]
    distance = note.scroll.distance

    def world(time, u):
        return geo.note_world(u, (distance(time, note.spawn) - base) * scale)

    if any(p.get("lerp_type") for p in keys):
        for time, u in _interval_samples(keys, beat):
            yield project_world(*world(time, u))
        return

    # Legacy paths interpolate already displaced 3D controls, so the curve
    # bends in world space even when the line itself is curved or tilted.
    index = bisect_right(keys, beat, key=_beat)
    controls = []
    progress = 0
    if index:
        controls.append(geo.world_point(note_position(note, beat)))
        if index < len(keys):
            a, b = _beat(keys[index - 1]), _beat(keys[index])
            progress = (beat - a) / (b - a)
    controls.extend(world(_beat(k), k.get("position", 0)) for k in keys[index:])
    for sample in _spline(controls, progress):
        yield project_world(*sample)
