"""Export Simple's local rating table and UnityFS bundles using the matching chart schema."""

import argparse
import json
from pathlib import Path

import brotli
import UnityPy
from google.protobuf import (
    descriptor_pb2,
    descriptor_pool,
    json_format,
    message_factory,
)

ROOT = Path(__file__).resolve().parent / "data"


def export_constants():
    """Resolve the B15 table through Unity's resource index, independent of the asset filename."""
    index = ROOT / "apk/assets/bin/Data/globalgamemanagers"
    if not index.is_file():
        return False
    env = UnityPy.load(str(index))
    for obj in env.objects:
        if obj.type.name != "ResourceManager":
            continue
        resource = dict(obj.read().m_Container).get("rating/rkschartconstants")
        if not resource:
            continue
        try:
            table = resource.deref().read().m_Script
        except FileNotFoundError:
            return False
        (ROOT / "Config_RksChartConstants.csv").write_text(table, encoding="utf-8", newline="")
        return True
    return False


def chart_reader():
    schema = descriptor_pb2.FileDescriptorSet.FromString((ROOT / "schema.pb").read_bytes())
    pool = descriptor_pool.DescriptorPool()
    for definition in schema.file:
        pool.Add(definition)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("SimpleProto.ChartData"))


def export(bundle, reader):
    env = UnityPy.load(bundle.read_bytes())
    for obj in env.objects:
        if obj.type.name == "MonoBehaviour":
            tree = obj.read_typetree()
            path = ROOT / "charts" / (Path(tree["m_Name"]).name + ".json")
            blob = bytes(tree["bytes"])
            if tree["compressFlag"]:
                blob = brotli.decompress(blob)
            chart = reader.FromString(blob)
            decoded = json_format.MessageToDict(
                chart, preserving_proto_field_name=True, use_integers_for_enums=True
            )
            path.write_text(json.dumps(decoded, ensure_ascii=False, indent=1), encoding="utf-8")
        elif obj.type.name == "AudioClip":
            clip = obj.read()
            for name, data in clip.samples.items():
                (ROOT / "music" / Path(name).name).write_bytes(data)
        elif obj.type.name == "Texture2D":
            texture = obj.read()
            path = ROOT / "covers" / (Path(texture.m_Name).name + ".png")
            texture.image.save(path, compress_level=1)
        elif obj.type.name == "TextAsset":
            asset = obj.read()
            (ROOT / (Path(asset.m_Name).name + ".csv")).write_text(asset.m_Script, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="提取本地 Simple 游戏资源")
    parser.add_argument("--constants-only", action="store_true", help="仅提取 B15 谱面定数表")
    args = parser.parse_args()
    exported = export_constants()
    if exported:
        print("Config_RksChartConstants.csv")
    else:
        print("未找到 B15 谱面定数表，请检查 data/apk 下的游戏资源。")
    if args.constants_only:
        raise SystemExit(0 if exported else 1)
    for directory in ("charts", "music", "covers"):
        (ROOT / directory).mkdir(exist_ok=True)
    reader = chart_reader()
    for pattern in ("config", "*chart", "*music", "*image"):
        for bundle in sorted((ROOT / "bundles").glob(pattern + ".bundle")):
            print(bundle.stem, flush=True)
            export(bundle, reader)
