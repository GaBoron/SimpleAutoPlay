"""Read the PlayingCanvas hierarchy and gameplay prefabs from Simple's Unity 2022 build."""

import json
import struct

import UnityPy

from simple_autoplay.paths import DATA

OUT = DATA / "scene"


def objects(name):
    folder = DATA / "apk/assets/bin/Data"
    parts = sorted(folder.glob(name + ".split*"), key=lambda p: int(p.suffix[6:]))
    raw = (
        b"".join(p.read_bytes() for p in parts) if parts else (DATA / "bundles" / name).read_bytes()
    )
    env = UnityPy.load(raw)
    return {o.path_id: o for o in env.objects}


def components(game, assets):
    return [assets[c.component.m_PathID] for c in game.m_Component]


def layout():
    assets = objects("level1")
    shared = objects("sharedassets1.assets")
    games = {k: o.read() for k, o in assets.items() if o.type.name == "GameObject"}
    playing = next(g for g in games.values() if g.m_Name == "PlayingCanvas")
    layout = {}

    # The player strips script type trees. Offsets below are relative to the
    # length-prefixed TMP string so localized placeholder lengths are harmless.
    def visit(game):
        parts = components(game, assets)
        transform = parts[0].read()
        name = game.m_Name
        box = {
            "x": transform.m_AnchoredPosition.x,
            "y": transform.m_AnchoredPosition.y,
            "w": transform.m_SizeDelta.x,
            "h": transform.m_SizeDelta.y,
        }
        for c in parts:
            if c.type.name != "MonoBehaviour":
                continue
            raw = c.get_raw_data()
            script = c.read(check_read=False).m_Script.m_PathID
            if script == 2264:
                size = struct.unpack_from("<I", raw, 88)[0]
                pos = 96 + (size + 3) // 4 * 4
                box.update(
                    text=raw[92 : 92 + size].decode(),
                    font=struct.unpack_from("<q", raw, pos + 4)[0],
                    size=struct.unpack_from("<f", raw, pos + 188)[0],
                    align=struct.unpack_from("<i", raw, pos + 216)[0],
                    vertical=struct.unpack_from("<i", raw, pos + 220)[0],
                )
            elif name == "PauseButton" and script == 2353:
                sprite = shared[struct.unpack_from("<q", raw, 92)[0]].read()
                shared[sprite.m_RD.texture.m_PathID].read().image.save(OUT / "pause.png")
        layout[name] = box
        for child in transform.m_Children:
            obj = games[assets[child.m_PathID].read().m_GameObject.m_PathID]
            if obj.m_Name == "Background" and name.startswith("ProgressSlide"):
                bg = assets[child.m_PathID].read()
                box.update(
                    w=bg.m_SizeDelta.x * bg.m_LocalScale.x, h=bg.m_SizeDelta.y * bg.m_LocalScale.y
                )
            if obj.m_Name != "PauseCanvas":
                visit(obj)

    visit(playing)
    return layout


def fonts():
    for asset in objects("sharedassets0.assets").values():
        if asset.type.name != "Font":
            continue
        font = asset.read()
        if font.m_Name in {
            "Comfortaa-Regular",
            "Comfortaa-Bold",
            "SourceHanSansCN-Regular",
            "SourceHanSansCN-Bold",
            "SourceHanSansJP-Regular",
            "SourceHanSansJP-Bold",
        }:
            (OUT / (font.m_Name + ".font")).write_bytes(bytes(font.m_FontData))


def particle_motion(d):
    """Read the constant, spherical and conical emitters used in the play scene."""
    shape = d["ShapeModule"]
    limit = d["ClampVelocityModule"]
    rotation = [
        d[key]["curve"] for key in ("RotationModule", "RotationBySpeedModule") if d[key]["enabled"]
    ]
    return {
        "cone": shape["type"] == 4,
        "angle": shape["angle"],
        "radius": shape["radius"]["value"],
        "gravity": d["InitialModule"]["gravityModifier"]["scalar"],
        "limit": limit["magnitude"]["scalar"] if limit["enabled"] else None,
        "dampen": limit["dampen"],
        "drag": limit["drag"]["scalar"] if limit["enabled"] else 0,
        "by_size": limit["multiplyDragByParticleSize"],
        "by_speed": limit["multiplyDragByParticleVelocity"],
        "spin_min": sum(r["minScalar"] if r["minMaxState"] == 3 else r["scalar"] for r in rotation),
        "world": bool(d["moveWithTransform"]),
    }


def particle(system, assets):
    d = system.read_typetree()
    go = assets[d["m_GameObject"]["m_PathID"]].read()
    renderer = components(go, assets)[2].read()
    material = assets[renderer.m_Materials[0].m_PathID].read()
    name = material.m_Name
    texture = dict(material.m_SavedProperties.m_TexEnvs)["_MainTex"].m_Texture
    assets[texture.m_PathID].read().image.save(OUT / (name + ".png"))
    initial = d["InitialModule"]
    emission = d["EmissionModule"]
    gradient = d["ColorModule"]["gradient"]["maxGradient"]
    velocity = d["VelocityModule"]
    speed = initial["startSpeed"]["scalar"]
    if velocity["enabled"]:
        speed *= velocity["speedModifier"]["scalar"]
    rotation = sum(
        d[key]["curve"]["scalar"]
        for key in ("RotationModule", "RotationBySpeedModule")
        if d[key]["enabled"]
    )
    return {
        "name": name,
        "delay": d["startDelay"]["scalar"],
        "intensity": dict(material.m_SavedProperties.m_Floats).get("_Intensity", 1),
        "speed": speed,
        "motion": particle_motion(d),
        "spin": rotation,
        "life": initial["startLifetime"]["scalar"],
        "rate": emission["rateOverTime"]["scalar"],
        "count": sum(int(v["countCurve"]["scalar"]) for v in emission["m_Bursts"]),
        "size": initial["startSize"]["scalar"],
        "sizes": [
            [v[k] for k in ("time", "value", "inSlope", "outSlope")]
            for v in d["SizeModule"]["curve"]["maxCurve"]["m_Curve"]
        ],
        "colors": [
            [gradient["ctime" + str(i)] / 65535, *[gradient["key" + str(i)][k] for k in "rgb"]]
            for i in range(gradient["m_NumColorKeys"])
        ],
        "alpha": [
            [gradient["atime" + str(i)] / 65535, gradient["key" + str(i)]["a"]]
            for i in range(gradient["m_NumAlphaKeys"])
        ],
    }


def effects():
    assets = objects("prefab.bundle")
    clip = next(
        o.read()
        for o in assets.values()
        if o.type.name == "AnimationClip" and o.peek_name() == "HitEffect_Perfect"
    )
    curves = {
        f.attribute: [[k.time, k.value, k.inSlope, k.outSlope] for k in f.curve.m_Curve]
        for f in clip.m_FloatCurves
    }
    particles = [particle(o, assets) for o in assets.values() if o.type.name == "ParticleSystem"]
    scales = {}
    for obj in assets.values():
        if obj.type.name == "GameObject":
            game = obj.read()
            if game.m_Name in ("HitEffect", "Ring", "Center"):
                scales[game.m_Name] = components(game, assets)[0].read().m_LocalScale.x
    return {"curves": curves, "particles": particles, "scales": scales}


def selector():
    """Read the free mode selector textures and chapter title typeface."""
    textures = {
        "ChapterIndexBackground",
        "MiddleLineHead",
        "sineCurveHorizontal1",
        "sineCurveHorizontal2",
        "SearchIcon",
        "1@2x",
        "LeftArrow",
        "ring",
    }
    for obj in objects("sharedassets1.assets").values():
        if obj.type.name == "Texture2D" and obj.peek_name() in textures:
            obj.read().image.save(OUT / (obj.peek_name() + ".png"))
        elif obj.type.name == "Font" and obj.peek_name() == "SourceHanSerifSC-Bold":
            (OUT / (obj.peek_name() + ".font")).write_bytes(bytes(obj.read().m_FontData))


def post_parameters():
    assets = objects("globalgamemanagers.assets")
    raw = next(
        o.get_raw_data()
        for o in assets.values()
        if o.type.name == "MonoBehaviour" and o.peek_name() == "Default Post FX Settings"
    )
    levels, limit, threshold, knee, intensity, mode = struct.unpack_from("<iifffi", raw, 68)
    return {
        "levels": levels,
        "limit": limit,
        "threshold": threshold,
        "knee": knee,
        "intensity": intensity,
        "aces": bool(mode),
    }


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    fonts()
    selector()
    scene = dict(layout=layout(), post=post_parameters(), **effects())
    (OUT / "scene.json").write_text(json.dumps(scene, indent=2, allow_nan=False), encoding="utf-8")
