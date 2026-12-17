"""Export the local UnityFS bundles using the matching Simple chart schema."""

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
    for directory in ("charts", "music", "covers"):
        (ROOT / directory).mkdir(exist_ok=True)
    reader = chart_reader()
    for pattern in ("config", "*chart", "*music", "*image"):
        for bundle in sorted((ROOT / "bundles").glob(pattern + ".bundle")):
            print(bundle.stem, flush=True)
            export(bundle, reader)
