"""Mix the original samples and encode constant-rate frames without screen capture."""

import math
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe

from chart import DATA, ROOT
from render import Renderer

RATE = 48000
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def pcm(path):
    with wave.open(str(path), "rb") as src:
        if (src.getframerate(), src.getnchannels(), src.getsampwidth()) != (RATE, 2, 2):
            raise ValueError(f"音轨格式不符 {path}")
        return np.frombuffer(src.readframes(src.getnframes()), "<i2").reshape(-1, 2)


def audio(chart, music, volume):
    if music:
        output = subprocess.check_output(
            [
                get_ffmpeg_exe(),
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(music),
                "-vn",
                "-ac",
                "2",
                "-ar",
                str(RATE),
                "-f",
                "s16le",
                "pipe:1",
            ],
            creationflags=HIDDEN,
        )
        if not output:
            raise ValueError("音频为空")
        samples = np.frombuffer(output, "<i2").reshape(-1, 2)
    else:
        if not chart.track.music.exists():
            raise ValueError(f"{chart.track.id} 未随包提供音乐，请指定音频")
        samples = pcm(chart.track.music)
    if not volume:
        return samples
    sounds = [
        pcm(DATA / "music" / (s + "Sound.wav")).astype(np.float32) * volume
        for s in ("TapAndHold", "SlideAndDrag")
    ]
    mixed = samples.astype(np.float32) * 0.5
    last = [-RATE, -RATE]
    for seconds, note, beat in chart.events:
        if note.long and beat != note.triggers[0]:
            continue
        index = round(seconds * RATE)
        if index - last[note.slide] < round(0.07 * RATE) or not 0 <= index < len(samples):
            continue
        last[note.slide] = index
        effect = sounds[note.slide]
        chunk = mixed[index : index + len(effect)]
        chunk += effect[: len(chunk)]
    return np.clip(mixed, -32768, 32767).astype("<i2")


def encode(
    chart,
    destination=None,
    *,
    height=1080,
    fps=60,
    aspect="16:9",
    speed=1,
    hud=True,
    volume=0.3,
    start=0,
    length=None,
    music=None,
    progress=None,
    cancel=None,
):
    destination = Path(destination or ROOT / "renders" / (chart.track.id + ".mp4")).resolve()
    if destination.suffix.lower() != ".mp4":
        raise ValueError("输出文件须为 MP4")
    if destination.exists():
        raise FileExistsError(f"已存在，请另选文件名 {destination}")
    if height not in (540, 720, 1080, 1440, 2160) or fps not in (30, 60, 120):
        raise ValueError("不支持的尺寸或帧率")
    if not 0.1 <= speed <= 5 or not 0 <= volume <= 2:
        raise ValueError("流速应在 0.1–5 之间，音量应在 0–2 之间")
    samples = audio(chart, music, volume)
    duration = len(samples) / RATE
    if not 0 <= start < duration or (length is not None and not length > 0):
        raise ValueError("请检查起点和片段时长")
    first = round(start * RATE)
    stop = len(samples) if length is None else min(len(samples), first + round(length * RATE))
    if stop <= first:
        raise ValueError("片段太短")
    frames = math.ceil((stop - first) * fps / RATE)
    renderer = Renderer(chart, height, speed, hud, aspect)
    destination.parent.mkdir(exist_ok=True, parents=True)
    # Publish only a finalized MP4. Cancellation leaves existing videos untouched.
    with TemporaryDirectory(dir=destination.parent, prefix=".render-") as folder:
        wav = Path(folder) / "mix.wav"
        mp4 = Path(folder) / "output.mp4"
        with wave.open(str(wav), "wb") as out:
            out.setparams((2, 2, RATE, 0, "NONE", ""))
            out.writeframes(samples[first:stop].tobytes())
        cmd = [
            get_ffmpeg_exe(),
            "-v",
            "error",
            "-nostdin",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgra",
            "-s",
            f"{renderer.width}x{height}",
            "-r",
            str(fps),
            "-i",
            "pipe:0",
            "-i",
            str(wav),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            "-metadata",
            "title=" + chart.track.title + " · " + chart.track.difficulty,
            str(mp4),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=HIDDEN) as proc:
            try:
                for i in range(frames):
                    if cancel and cancel.is_set():
                        raise InterruptedError("已取消")
                    pixels = renderer.frame(first / RATE + i / fps, duration)
                    proc.stdin.write(memoryview(pixels).cast("B"))
                    if progress and i % max(1, fps // 4) == 0:
                        progress(i / frames)
                proc.stdin.close()
                if proc.wait():
                    raise RuntimeError(f"FFmpeg 编码失败，退出码 {proc.returncode}")
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                raise
        if cancel and cancel.is_set():
            raise InterruptedError("已取消")
        mp4.rename(destination)
    if progress:
        progress(1)
    return destination
