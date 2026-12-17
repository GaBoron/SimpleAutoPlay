# 第三方声明

## Simple 与游戏资源

Simple Auto Play 是独立的非官方工具，与 Simple 的开发、发行及内容提供方没有隶属关系，也未获得其官方背书。项目在选曲界面和视频渲染中参考了游戏的视觉设计，运行时从使用者自行准备的本地文件读取曲包和难度配置、谱面、音乐、音效、曲绘、界面图形、字体、材质与动画数据。

**本项目不提供游戏安装包、资源文件、谱面描述文件或下载服务。** 游戏名称、标识及各项内容的权利归各自权利人所有。界面中的曲师、曲绘作者和谱师署名来自本地配置。项目的 [MIT 许可](LICENSE) 仅适用于本项目原创代码，不授予对游戏资源、第三方作品或导出内容中所含素材的使用或再分发权。请自行确认获取、使用及发布相关内容所需的授权。

## 运行依赖

本仓库提供源码和 [依赖清单](requirements.txt)。下表列出各组件的用途和上游许可信息。实际安装版本及随附组件的完整声明请查阅各软件包的许可证、版权文件和构建信息。

| 组件与上游 | 用途 | 许可信息 |
| --- | --- | --- |
| [UnityPy](https://github.com/K0lb3/UnityPy) · K0lb3 | 读取 Unity 资源、场景与预制体 | MIT |
| [Brotli](https://github.com/google/brotli) · Brotli Authors | 解压谱面数据 | MIT |
| [Protocol Buffers](https://github.com/protocolbuffers/protobuf) · Google | 按本地描述文件解析谱面 | BSD-3-Clause |
| [PySide6 Essentials、Shiboken6](https://www.qt.io/qt-for-python) · Qt for Python | Qt 桌面界面与 Python 绑定 | 开源包标注 LGPL-3.0-only、GPL-2.0-only 或 GPL-3.0-only，具体 Qt 模块以其随附许可为准 |
| [Pillow](https://github.com/python-pillow/Pillow) · Pillow contributors | 处理曲绘缩略图和背景 | MIT-CMU |
| [NumPy](https://numpy.org/) · NumPy Developers | 音频混合、帧缓冲 | BSD-3-Clause，另含随包组件声明 |
| [skia-python](https://github.com/skia-python/skia-python) · Kota Yamaguchi | Skia 图形绑定、文字与 HDR 绘制 | BSD-3-Clause |
| [ModernGL](https://github.com/moderngl/moderngl)、[glcontext](https://github.com/moderngl/glcontext) | 离屏 OpenGL 上下文、泛光与调色 | MIT |
| [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) · ImageIO | 定位并调用 FFmpeg | Python 包使用 BSD-2-Clause，FFmpeg 可执行文件单独许可 |

## 编码器与字体

工具通过独立进程调用 [FFmpeg](https://ffmpeg.org/legal.html) 解码音频、编码和封装视频。实际许可证取决于所安装的构建。开发时核对的 Windows 构建随 imageio-ffmpeg 0.8.2 安装，其 `-L` 输出为 GPL-3.0-or-later。可用以下命令查看本机版本和完整声明。

```powershell
$ffmpeg = .\.venv\Scripts\python.exe -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())"
& $ffmpeg -version
& $ffmpeg -L
```

H.264 硬件编码通过 FFmpeg 调用 NVIDIA NVENC，需要使用者本机的显卡和驱动。兼容模式使用 FFmpeg 构建中的 libx264。仓库不包含编码器二进制文件、驱动或 SDK。

工具从本地场景读取 Comfortaa、思源黑体和思源宋体等字体。仓库不附带字体文件。字体及其变体的授权和署名以实际文件及随附声明为准。
