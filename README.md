# Simple Auto Play

从本机的 Simple 谱面和游戏资源离线渲染 H.264 / AAC 视频。每帧按音频时间计算，可以直接定位到曲中。运行时需要 Windows、Python 3.13、PySide6 和支持 OpenGL 3.3 的显卡驱动。

![Windows](docs/badges/windows.svg) ![Python 3.13](docs/badges/python.svg) [![资源准备](docs/badges/prepare-resources.svg)](#游戏资源) [![视频导出](docs/badges/export.svg)](#选曲和导出) [![命令行](docs/badges/cli.svg)](#命令行) [![渲染测试](docs/badges/testing.svg)](#验证渲染) [![MIT 许可证](docs/badges/mit.svg)](LICENSE)

## 游戏资源

**本项目不提供游戏资源。** 请自行获取有权使用的 Simple 游戏资源并在本地准备。仓库不包含 APK、资源包、谱面描述文件或提取后的素材，也不会自动下载这些内容。导出或发布曲绘和视频前，请确认相关内容的使用权限。

在项目目录中运行 `uv venv --python 3.13` 和 `uv pip install -r requirements.txt` 安装环境。已有配套数据时，可直接使用本地的 `data` 目录。若要自行提取，需要先准备以下输入。

| 路径 | 自行准备的内容 |
| --- | --- |
| `data/apk/` | 已解包的游戏文件树，包含 `assets/bin/Data/` |
| `data/bundles/` | 与该构建对应的 UnityFS 资源包，包括配置、谱面、曲绘、音乐与预制体 |
| `data/schema.pb` | 与谱面格式匹配的 Protobuf 描述符集 |

提取器仅适配对应的游戏构建。在项目根目录运行以下命令会重建配置、谱面、音频、曲绘、界面和特效资源，运行前请备份自行修改过的派生文件。

```powershell
.\.venv\Scripts\python.exe -m tools.extract
.\.venv\Scripts\python.exe -m tools.extract_scene
```

生成的文件位于 `data/Config_*.csv` 和 `data` 下的 `charts`、`music`、`covers`、`scene` 目录。请将游戏资源和个人导出文件保留在本地。

已有曲库时，旧版 `scene.json` 仍可使用。要让粒子采用预制体中的发射形状、限速、重力和阻力参数，只需重新运行 `.\.venv\Scripts\python.exe -m tools.extract_scene`，无需再次提取谱面或音乐。

已有曲库但缺少定数时，准备好对应版本的 `data/apk/` 后，运行 `.\.venv\Scripts\python.exe -m tools.extract --constants-only`，仅提取游戏的 B15 定数表到 `data/Config_RksChartConstants.csv`。找不到匹配定数的谱面只显示原难度。

## 选曲和导出

双击 `SimpleAutoPlay.cmd`，点击左上角的曲包名切换曲包。曲包、曲目和难度按游戏配置排列。按 `Ctrl+F` 可在当前曲包搜索曲名、曲师、谱师、曲绘作者、难度或谱面 ID。

- 点选曲目后切换难度，查看对应的谱师和判定数。点击曲绘可放大查看，点击「导出曲绘」保存解包后的原尺寸 PNG。
- 在选曲页或预览导出页点击「复制歌曲信息」，可直接粘贴到视频简介。内容包括曲名、曲师、曲绘、章节，以及从高到低排列的全部难度和对应谱师。难度后的括号内是谱面定数，例如 `CL 12+ (12.7)`。搜索只命中一张谱面时，仍会复制整首歌的信息。
- 点击「预览与导出」或双击曲目。拖动时间轴预览静帧，点击「设为起点」或手动输入秒数。起点为 0 且时长留空时导出整曲。按 `Esc` 返回选曲。
- 流速只影响移动距离，歌曲速度和判定时间保持不变。
- 「画幅」可从列表选择，也可以输入宽高比，如 `4:3`。「分辨率」设置高度，宽度按画幅取最近的偶数。宽高比小于 2∶1 时按宽度适配游玩区域，达到 2∶1 后按高度适配，两侧显示更多内容。
- 打击音调为 0% 可仅使用歌曲原声。关闭游戏界面可隐藏歌曲信息、进度、连击和分数。
- 点击「导出 MP4」选择新文件名。默认目录为 `renders`。编码过程中可以取消，已存在的文件会保留。
- 缺少原曲时点击「补充音频」指定与谱面对齐的音轨。视频长度以所选音频为准。
- 默认优先使用 GPU 绘制与 NVIDIA NVENC 编码，按可用显存、画幅和片段长度调整并行数。不支持 NVENC 时自动切换到 x264。若要禁止回退，可选择「GPU 绘制 + NVENC」。兼容模式仍使用 OpenGL 处理泛光和调色。

## 命令行

在项目根目录中用 PowerShell 运行。无参数时打开选曲窗口。直接使用 Python 时，可将下方的 `.\SimpleAutoPlay.cmd` 换成 `.\.venv\Scripts\python.exe -m simple_autoplay`。

```powershell
.\SimpleAutoPlay.cmd --list
.\SimpleAutoPlay.cmd Ember_CL --aspect 16:9 --height 1080
.\SimpleAutoPlay.cmd Ember_CL --start 30 --length 20 --height 720 --fps 60 --volume 0 -o .\renders\clip.mp4
.\SimpleAutoPlay.cmd --help
```

命令行未指定参数时输出 1080p、60 fps、1× 流速，画面比例为 16∶9。支持 540p、720p、1080p、1440p、2160p，以及 30、60、120 fps。

使用 `--acceleration auto` 自动选择加速方式，`gpu` 强制使用 GPU 绘制与 NVENC，`cpu` 使用兼容模式。

## 还原范围

视频覆盖歌曲播放阶段，不含选曲、解锁演出和结算页面。

- 判定线支持曲线、圆弧、椭圆、多边形和透视翻转。短键宽度跟随判定线的局部长度和缩放，曲线上的音符按弧长定位。青色圆点表示多押，装饰键可以参与标记，但不会增加连击。
- 旧式长条经过空间控制点，新式长条按每段的缓动移动。同一根长条内相差不超过 0.0001 拍的重复判定会合并。拖键的中间判定播放打击音，尾判只显示光圈。
- 谱面文字使用独立图层，关闭游戏界面后仍会显示。泛光和调色只作用于游玩场景。粒子在松手后继续消散，跳转时间轴时会按目标时刻重建。
- 粒子轨迹、曲线采样、文字排版和泛光边缘可能与游戏有差异。打击音与原曲混合后若超出 16 位采样范围，整曲会等比例降低音量。

## 验证渲染

日常测试覆盖时间映射、判定事件、几何、特效和导出。图形测试需要本地场景资源。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s test -v
```

准备好本地曲库和场景资源后，可另行运行全库检查。它会检查判定线关键帧和相邻帧的中点、长条接触位置、GPU 与兼容模式各自的回跳一致性，以及有原曲的谱面在默认音量下的混音峰值。检查在内存中进行，不生成视频。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s test -p check_library.py -v
```

## 开源许可

项目原创代码采用 [MIT 许可](LICENSE)。游戏内容与第三方组件各自适用独立的许可和权利声明，详见[第三方声明](THIRD_PARTY_NOTICES.md)。
