"""Command line interface and desktop launcher."""

import argparse
import sys

from chart import Chart, library
from video import encode


def main():
    if len(sys.argv) == 1:
        from desktop import launch

        launch()
        return
    parser = argparse.ArgumentParser(description="Simple 谱面 Auto Play 视频")
    parser.add_argument("chart", nargs="?", help="谱面 ID，例如 Ember_CL")
    parser.add_argument("--list", action="store_true", help="列出所有谱面")
    parser.add_argument("-o", "--output", help="输出 MP4 路径")
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--aspect", default="16:9", help="画面宽高比，例如 4:3")
    parser.add_argument("--fps", type=int, default=60)
    parser.add_argument("--start", type=float, default=0, help="起点（秒）")
    parser.add_argument("--length", type=float, help="片段时长（秒）")
    parser.add_argument("--speed", type=float, default=1, help="音符流速倍率")
    parser.add_argument("--volume", type=float, default=0.3, help="打击音音量，0 为关闭")
    parser.add_argument("--music", help="替代音频文件")
    parser.add_argument(
        "--acceleration",
        choices=("auto", "gpu", "cpu"),
        default="auto",
        help="自动选择、GPU 绘制与 NVENC、兼容模式",
    )
    parser.add_argument("--no-hud", action="store_true")
    args = parser.parse_args()
    tracks = library()
    if args.list:
        for name, t in tracks.items():
            print(
                name,
                t.title,
                t.difficulty,
                t.artist,
                "" if t.music.exists() else "缺音频",
                sep="\t",
            )
        return
    if args.chart not in tracks:
        parser.error("找不到谱面，请使用 --list 查看可选 ID")
    try:
        path = encode(
            Chart(tracks[args.chart]),
            args.output,
            height=args.height,
            fps=args.fps,
            aspect=args.aspect,
            start=args.start,
            length=args.length,
            speed=args.speed,
            volume=args.volume,
            music=args.music,
            hud=not args.no_hud,
            acceleration=args.acceleration,
            status=print,
            progress=lambda v: print(f"\r{v:.1%}", end="", flush=True),
        )
        print("\n", path)
    except (ValueError, OSError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
