"""Bounded parallel rendering with a GPU encoder and frame-accurate segment boundaries."""

import math
import multiprocessing as mp
import os
import subprocess
from concurrent.futures import FIRST_EXCEPTION, ProcessPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe

from simple_autoplay.rendering.motion import aspect_ratio

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NVENC = [
    "-c:v",
    "h264_nvenc",
    "-preset",
    "p5",
    "-tune",
    "hq",
    "-rc",
    "vbr",
    "-cq",
    "15",
    "-b:v",
    "0",
    "-rc-lookahead",
    "20",
    "-spatial-aq",
    "1",
]
SOFTWARE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16"]


@dataclass(frozen=True)
class Settings:
    height: int
    aspect: str
    fps: int
    speed: float
    hud: bool
    start: float
    duration: float

    @property
    def width(self):
        return round(self.height * aspect_ratio(self.aspect) / 2) * 2


def free_vram():
    try:
        result = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits", "-i", "0"],
            creationflags=HIDDEN,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
        return int(result.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def worker_count(pixels, frames, available):
    if available is None:
        return 1
    # Each worker has its own GL context, 4x MSAA HDR target, bloom pyramid,
    # NVENC lookahead and reference frames. Leave room for the display driver.
    footprint = 300 + math.ceil(pixels * 155 / 2**20)
    return max(1, min(6, (os.cpu_count() or 1) // 3, frames // 360, (available - 512) // footprint))


def can_encode(config):
    size = f"{config.width}x{config.height}"
    # Probe the actual resolution and driver, even if ffmpeg lists NVENC.
    proc = subprocess.run(
        [
            get_ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=s={size}:r={config.fps}",
            "-frames:v",
            "1",
            *NVENC,
            "-pix_fmt",
            "yuv420p",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        check=False,
        creationflags=HIDDEN,
    )
    return proc.returncode == 0


class AccelerationError(RuntimeError):
    pass


def segment(chart, config, path, first, stop, gpu, report, cancel):
    from simple_autoplay.rendering.render import Renderer

    try:
        renderer = Renderer(chart, config.height, config.speed, config.hud, config.aspect, gpu=gpu)
    except (RuntimeError, AttributeError, ValueError) as exc:
        if gpu:
            raise AccelerationError(str(exc)) from exc
        raise
    args = [
        get_ffmpeg_exe(),
        "-v",
        "error",
        "-nostdin",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgra",
        "-s",
        f"{renderer.width}x{renderer.height}",
        "-r",
        str(config.fps),
        "-i",
        "pipe:0",
        "-an",
        *(NVENC if gpu else SOFTWARE),
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    with (
        closing(renderer),
        subprocess.Popen(
            args, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDDEN
        ) as proc,
    ):
        try:
            for i in range(first, stop):
                if cancel and cancel.is_set():
                    raise InterruptedError("已取消")
                pixels = renderer.frame(config.start + i / config.fps, config.duration)
                proc.stdin.write(memoryview(pixels).cast("B"))
                if (i - first) % 10 == 0:
                    report(i - first + 1)
            proc.stdin.close()
            if proc.wait():
                raise BrokenPipeError
            report(stop - first)
        except BrokenPipeError as exc:
            msg = proc.stderr.read().decode(errors="replace").strip()
            error = AccelerationError if gpu else RuntimeError
            raise error(msg or "视频编码失败") from exc
        finally:
            if proc.poll() is None:
                proc.kill()


def init_worker(counts, cancel):
    global _counts, _cancel
    _counts, _cancel = counts, cancel


def run_worker(index, chart, config, path, first, stop):
    def report(n):
        _counts[index] = n

    segment(chart, config, path, first, stop, True, report, _cancel)


def render_segments(chart, config, folder, frames, workers, gpu, progress, cancel):
    paths = [folder / f"{'gpu' if gpu else 'cpu'}{i}.mp4" for i in range(workers)]
    chunks = [
        (path, frames * i // workers, frames * (i + 1) // workers) for i, path in enumerate(paths)
    ]
    parts = [(path, (end - start) / config.fps) for path, start, end in chunks]
    if workers == 1:
        segment(chart, config, paths[0], 0, frames, gpu, lambda n: progress(n / frames), cancel)
        return parts

    ctx = mp.get_context("spawn")
    counts = ctx.RawArray("i", workers)
    stop = ctx.Event()
    with ProcessPoolExecutor(
        workers, mp_context=ctx, initializer=init_worker, initargs=(counts, stop)
    ) as pool:
        try:
            jobs = [
                pool.submit(
                    run_worker,
                    i,
                    chart,
                    config,
                    path,
                    first,
                    end,
                )
                for i, (path, first, end) in enumerate(chunks)
            ]
            while True:
                if cancel and cancel.is_set():
                    raise InterruptedError("已取消")
                done, pending = wait(jobs, timeout=0.15, return_when=FIRST_EXCEPTION)
                for job in done:
                    job.result()
                progress(sum(counts) / frames)
                if not pending:
                    return parts
        finally:
            stop.set()


def render_video(chart, config, folder, frames, mode, progress, cancel, status):
    if mode not in ("auto", "gpu", "cpu"):
        raise ValueError("未知的加速模式")
    if mode != "cpu" and can_encode(config):
        workers = worker_count(config.width * config.height, frames, free_vram())
        status(f"GPU 绘制 · NVENC × {workers}")
        try:
            return render_segments(chart, config, folder, frames, workers, True, progress, cancel)
        except AccelerationError:
            if mode == "gpu":
                raise
            if cancel and cancel.is_set():
                raise InterruptedError("已取消") from None
    elif mode == "gpu":
        raise ValueError("当前设备或画幅不支持 H.264 NVENC，请改用自动模式。")
    status("兼容模式 · x264" if mode == "cpu" else "自动回退 · x264")
    return render_segments(chart, config, folder, frames, 1, False, progress, cancel)


def mux(parts, wav, output, title):
    listing = Path(output).with_suffix(".txt")
    # MP4 container durations are rounded to milliseconds. The concat demuxer
    # needs the actual frame spans to preserve cadence across segment boundaries.
    listing.write_text(
        "".join(f"file '{path.name}'\nduration {seconds:.6f}\n" for path, seconds in parts),
        encoding="ascii",
    )
    args = [
        get_ffmpeg_exe(),
        "-v",
        "error",
        "-nostdin",
        "-f",
        "concat",
        "-safe",
        "1",
        "-i",
        str(listing),
        "-i",
        str(wav),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=" + title,
        str(output),
    ]
    result = subprocess.run(args, capture_output=True, check=False, creationflags=HIDDEN)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace") or "音视频合并失败")
