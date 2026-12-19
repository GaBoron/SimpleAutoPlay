"""Command line interface and desktop launcher."""

import argparse
import sys

from .chart import Chart, library
from .paths import DATA


def require_data(*, scene=True):
    missing = [
        f"Config_{key}.csv"
        for key in ("Chapter", "Music", "Chart")
        if not (DATA / f"Config_{key}.csv").is_file()
    ]
    if not any((DATA / "charts").glob("*.json")):
        missing.append("charts/*.json")
    if scene and not (DATA / "scene/scene.json").is_file():
        missing.append("scene/scene.json")
    if missing:
        raise SystemExit(
            "缺少本地游戏资源（data 目录）："
            + "、".join(missing)
            + "。请按 README 的「游戏资源」一节自行准备。"
        )


def main():
    if len(sys.argv) == 1:
        require_data()
        from .ui.desktop import launch

        launch()
        return
    parser = argparse.ArgumentParser(
        prog="SimpleAutoPlay.cmd", description="Simple 谱面 Auto Play 视频"
    )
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
    require_data(scene=not args.list)
    tracks = library()
    if args.list:
        for name, t in tracks.items():
            print(
                name,
                t.title,
                t.difficulty_label,
                t.artist,
                "" if t.music.exists() else "缺音频",
                sep="\t",
            )
        return
    if args.chart not in tracks:
        parser.error("找不到谱面，请使用 --list 查看可选 ID")
    from .export.video import encode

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
