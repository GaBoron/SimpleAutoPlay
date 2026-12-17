# Simple Auto Play

从本机的 Simple 谱面和游戏资源离线渲染 H.264 / AAC 视频。每帧按音频时间计算，可以直接定位到曲中。运行时需要 Windows、Python 3.13、Tk 和支持 OpenGL 3.3 的显卡驱动。

## 选曲和导出

双击 `SimpleAutoPlay.cmd`，搜索曲名、作者或谱面 ID，再点选难度。拖动时间轴可预览静帧，点击「设为起点」或手动输入秒数即可指定导出起点。起点为 0 且时长留空时导出整曲。

- 窗口默认选中《IF = Infinity》OL 13，使用 1.2× 流速、2038×1440 和 60 fps。流速只影响移动距离，歌曲速度和判定时间保持不变。
- 「画幅」可选 16∶9 或 2038∶1440。「分辨率」设置高度，宽度按画幅取最近的偶数。改变画幅会重新计算相机视野。
- 打击音调为 0% 可仅使用歌曲原声。关闭游戏界面可隐藏歌曲信息、进度、连击和分数。
- 点击「导出 MP4」选择新文件名。默认目录为 `renders`。编码过程中可以取消，已存在的文件会保留。
- `Sever_CL` 缺少配套音频。选中后可自行指定与谱面对齐的音轨，视频长度以所选音频为准。

## 命令行

在项目目录中用 PowerShell 运行。无参数时打开选曲窗口。

```powershell
.\SimpleAutoPlay.cmd --list
.\SimpleAutoPlay.cmd IFInfinity_OL --aspect 2038:1440 --height 1440 --speed 1.2
.\SimpleAutoPlay.cmd IFInfinity_OL --start 162 --length 20 --height 720 --fps 60 --volume 0 -o .\renders\clip.mp4
.\SimpleAutoPlay.cmd --help
```

命令行未指定参数时输出 1080p、60 fps、1× 流速，画面比例为 16∶9。支持 540p、720p、1080p、1440p、2160p，以及 30、60、120 fps。

## 本地资源

请保留项目中的 `data` 目录。仅复制 Git 仓库无法取得游戏资产。

| 路径 | 内容 |
| --- | --- |
| `data/apk` | 解包的 APK 文件树 |
| `data/bundles`、`data/schema.pb` | 当前构建对应的 UnityFS 包与谱面描述 |
| `data/charts`、`data/Config_*.csv` | 可读谱面、歌曲和难度配置 |
| `data/music`、`data/covers` | 音乐、打击音和封面 |
| `data/scene` | 字体、贴图、游戏界面布局和动画参数 |

本机已配置好环境。迁移时请复制 `data`，在项目目录中用 `uv venv --python 3.13` 和 `uv pip install -r requirements.txt` 重建环境。若需从已解出的资源重建 JSON、音频或场景，分别运行 `.\.venv\Scripts\python.exe extract.py` 和 `.\.venv\Scripts\python.exe extract_scene.py`。重建会改写对应的派生文件，请先备份自行编辑过的谱面。提取器只适配当前构建的本地资源和描述文件。

## 还原范围

渲染器读取游戏的曲线、颜色、时间轴、文字和判定事件。界面使用 PlayingCanvas 的布局和包内字体。泛光和色调映射由离屏图形管线计算。每帧分别计算每个物件的颜色、强度与透明度。中心圆点与外框独立于发光条，青色用于多点同时按下。长条包含头、尾和谱面额外标记的判定点，同一条内的重复判定只算一次。粒子运动、曲线采样、文字排版和泛光边缘可能与游戏有差异。视频覆盖歌曲播放阶段，不含选曲、解锁演出和结算页面。

### 对照实机

《IF = Infinity》OL 13 的总判定数为 3586。可在 104–106 秒观察右侧音符的亮度跳变，在 168–174 秒检查放射状演出与透视。实机无输入时会出现 Miss 光圈，未按住的长条会变淡。Auto Play 按全 Perfect 处理，保留长条亮度和命中粒子。对照录屏时应按音乐和未判定物件定位，避免用 Miss 光圈出现时刻代替命中时刻。

运行 `.\.venv\Scripts\python.exe -m unittest discover -s test -v` 可检查时间映射、音符事件和渲染行为。图形测试需要本地场景与对应曲目。
