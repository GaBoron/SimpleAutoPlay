"""Simple desktop selector, preview, and background video export."""

import math
import subprocess
import sys
import wave
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from simple_autoplay.chart import Chart, library
from simple_autoplay.export.video import RATE, audio, encode
from simple_autoplay.paths import RENDERS
from simple_autoplay.rendering.motion import aspect_ratio
from simple_autoplay.rendering.render import ASPECTS, Renderer

from .interface import (
    CENTER,
    DIM,
    HAND,
    PURPLE,
    SMOOTH,
    Action,
    Choice,
    FitLabel,
    Stage,
    asset,
    button,
    label,
    painter,
    style,
)
from .selection import CopySongButton, Gallery, Picker


def stamp(seconds):
    tenths = round(seconds * 10)
    return f"{tenths // 600:02d}:{tenths % 600 / 10:04.1f}"


def duration(chart):
    if chart.track.music.exists():
        with wave.open(str(chart.track.music)) as stream:
            return stream.getnframes() / stream.getframerate()
    return max(chart.hits, default=0) + 1


class Export(QThread):
    progress = Signal(float)
    status = Signal(str)

    def __init__(self, chart, path, params):
        super().__init__()
        self.chart = chart
        self.path = path
        self.params = params
        self.cancel = Event()
        self.error = None

    def run(self):
        try:
            encode(
                self.chart,
                self.path,
                cancel=self.cancel,
                progress=self.progress.emit,
                status=self.status.emit,
                **self.params,
            )
        except Exception as error:  # noqa: BLE001 - marshal encoder errors back to the window
            self.error = error


class Frame(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(CENTER)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image = QPixmap()

    def show_image(self, pix):
        self.image = pix
        self.fit()

    def fit(self):
        if not self.image.isNull():
            self.setPixmap(
                self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, SMOOTH)
            )

    def paintEvent(self, event):
        if not self.image.isNull():
            p = painter(self)
            for name in ("sineCurveHorizontal1", "sineCurveHorizontal2"):
                p.drawPixmap(0, self.height() // 2 - 40, self.width(), 80, asset(name))
            p.end()
        super().paintEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class Preview(QWidget):
    back = Signal()

    def __init__(self, tracks):
        super().__init__()
        self.chart = None
        self.renderer = None
        self.music = None
        self.job = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.draw)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(35, 23, 35, 24)
        layout.setSpacing(14)
        head = QHBoxLayout()
        self.return_button = button("返回选曲", lambda: self.back.emit(), "LeftArrow")
        head.addWidget(self.return_button)
        head.addSpacing(12)
        self.name = FitLabel(24, True)
        head.addWidget(self.name, 1)
        self.chart_id = label("", 15, True, DIM)
        head.addWidget(self.chart_id)
        self.copy_info = CopySongButton(tracks)
        head.addWidget(self.copy_info)
        layout.addLayout(head)
        self.picture = Frame()
        layout.addWidget(self.picture, 1)
        timeline = QHBoxLayout()
        self.clock = label("", 15, True)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimumHeight(26)
        self.slider.setCursor(HAND)
        self.slider.setSingleStep(17)
        self.slider.setPageStep(1000)
        self.slider.valueChanged.connect(self.schedule)
        self.slider.setAccessibleName("谱面预览时间")
        timeline.addWidget(self.clock)
        timeline.addSpacing(12)
        timeline.addWidget(self.slider, 1)
        timeline.addSpacing(12)
        timeline.addWidget(button("设为起点", self.capture))
        layout.addLayout(timeline)

        self.settings = QWidget()
        grid = QGridLayout(self.settings)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(13)
        grid.setVerticalSpacing(6)
        self.fields = {}
        for i, (key, name, choices, default) in enumerate(
            [
                ("height", "分辨率", ["540p", "720p", "1080p", "1440p", "2160p"], "1080p"),
                ("aspect", "画幅", ASPECTS, ASPECTS[0]),
                ("fps", "帧率", ["30", "60", "120"], "60"),
                ("speed", "流速", ["0.5", "0.75", "1", "1.2", "1.25", "1.5", "2"], "1"),
                ("volume", "打击音", ["0%", "15%", "30%", "45%", "60%", "80%"], "30%"),
                ("start", "起点（秒）", None, "0"),
                ("length", "时长（秒）", None, ""),
            ]
        ):
            grid.addWidget(label(name, 14, True, DIM), 0, i)
            if choices:
                obj = Choice()
                obj.addItems(choices)
                obj.setCurrentText(default)
                obj.setEditable(key == "aspect")
                if key in ("aspect", "speed"):
                    obj.currentTextChanged.connect(self.schedule)
            else:
                obj = QLineEdit(default)
                obj.setPlaceholderText("至曲末" if key == "length" else "0")
            obj.setAccessibleName(name)
            obj.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            grid.setColumnStretch(i, 1)
            self.fields[key] = obj
            grid.addWidget(obj, 1, i)
        self.hud = QCheckBox("显示游戏界面")
        self.hud.setChecked(True)
        self.hud.toggled.connect(self.schedule)
        grid.addWidget(self.hud, 2, 0, 1, 2)
        self.music_button = button("替换音频", self.choose_music)
        grid.addWidget(self.music_button, 2, 2, 1, 2)
        self.mode = Choice()
        self.mode.addItem("自动加速（优先 GPU）", "auto")
        self.mode.addItem("GPU 绘制 + NVENC", "gpu")
        self.mode.addItem("兼容模式 · x264", "cpu")
        self.mode.setAccessibleName("导出加速方式")
        grid.addWidget(label("视频编码", 14, True, DIM), 2, 4, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.mode, 2, 5, 1, 2)
        layout.addWidget(self.settings)

        bottom = QHBoxLayout()
        bottom.setSpacing(24)
        state = QVBoxLayout()
        self.status = FitLabel(15, True, PURPLE)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(7)
        self.bar.setTextVisible(False)
        self.bar.hide()
        state.addWidget(self.status)
        state.addWidget(self.bar)
        state.addSpacing(7)
        bottom.addLayout(state, 1)
        self.action = Action("导出 MP4", self.export)
        bottom.addWidget(self.action)
        layout.addLayout(bottom)

    def load(self, chart):
        self.name.setText(f"{chart.track.title}    {chart.track.difficulty_label}")
        self.chart_id.setText(chart.track.id)
        self.copy_info.set_song(chart.track)
        if chart is not self.chart:
            self.chart = chart
            self.renderer = None
            self.music = None
            self.fields["start"].setText("0")
            self.fields["length"].clear()
            self.set_duration(duration(chart))
            self.slider.setValue(
                round(chart.hits[len(chart.hits) // 3] * 1000) if chart.hits else 0
            )
            self.bar.setValue(0)
            self.bar.hide()
        self.schedule()

    def capture(self):
        self.fields["start"].setText(f"{self.slider.value() / 1000:.3f}")

    def set_duration(self, seconds):
        self.duration = seconds
        self.slider.setRange(0, max(0, math.ceil(seconds * 1000) - 1))
        original = self.chart.track.music.exists()
        self.music_button.setText(
            ("恢复原曲" if self.music else "替换音频")
            if original
            else ("重新选择音频" if self.music else "补充音频")
        )
        self.status.setText(
            Path(self.music).name
            if self.music
            else "拖动时间轴预览谱面"
            if original
            else "本谱面缺少原曲，请先补充音频"
        )
        self.schedule()

    def choose_music(self):
        if self.music and self.chart.track.music.exists():
            self.music = None
            self.set_duration(duration(self.chart))
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择与谱面对齐的音频", "", "音频 (*.wav *.mp3 *.flac *.ogg *.m4a);;所有文件 (*)"
        )
        if path:
            try:
                length = len(audio(self.chart, path, 0)) / RATE
            except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
                QMessageBox.warning(self, "读取失败", "无法解码这段音频，请换一个文件。")
                return
            self.music = path
            self.set_duration(length)

    def schedule(self):
        if self.chart:
            self.timer.start(18)

    def draw(self):
        second = self.slider.value() / 1000
        self.clock.setText(f"{stamp(second)}   /   {stamp(self.duration)}")
        aspect = self.fields["aspect"].currentText()
        try:
            height = min(540, round(960 / aspect_ratio(aspect)))
        except ValueError as error:
            self.picture.image = QPixmap()
            self.picture.setText(str(error))
            return
        if self.renderer is None or self.renderer.aspect != aspect:
            self.renderer = Renderer(self.chart, height, aspect=aspect)
        self.renderer.speed = float(self.fields["speed"].currentText())
        self.renderer.hud = self.hud.isChecked()
        pixels = self.renderer.frame(second, self.duration)
        image = QImage(
            pixels.data, self.renderer.width, height, pixels.strides[0], QImage.Format.Format_RGB32
        )
        self.picture.show_image(QPixmap.fromImage(image))

    def parameters(self):
        def value(key):
            return self.fields[key].currentText()

        aspect_ratio(value("aspect"))
        try:
            start = float(self.fields["start"].text().strip() or 0)
            raw = self.fields["length"].text().strip()
            length = float(raw) if raw else None
        except ValueError as error:
            raise ValueError("请用秒数填写起点和时长。") from error
        if not 0 <= start < self.duration or (
            length is not None and (not math.isfinite(length) or length <= 0)
        ):
            raise ValueError("起点须在音频内，时长须大于零或留空。")
        return {
            "height": int(value("height")[:-1]),
            "aspect": value("aspect"),
            "fps": int(value("fps")),
            "speed": float(value("speed")),
            "volume": int(value("volume")[:-1]) / 100,
            "start": start,
            "length": length,
            "music": self.music,
            "hud": self.hud.isChecked(),
            "acceleration": self.mode.currentData(),
        }

    def export(self):
        if self.job:
            self.job.cancel.set()
            self.action.setEnabled(False)
            self.status.setText("正在取消导出…")
            return
        track = self.chart.track
        if not self.music and not track.music.exists():
            self.choose_music()
            if not self.music:
                return
        try:
            settings = self.parameters()
        except ValueError as error:
            QMessageBox.warning(self, "导出设置", str(error))
            return
        RENDERS.mkdir(exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出视频",
            str(RENDERS / (track.id + ".mp4")),
            "MP4 (*.mp4)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        if Path(path).exists():
            QMessageBox.warning(self, "文件已存在", "请选择新的文件名，以保留原视频。")
            return
        self.start_export(path, settings)

    def start_export(self, path, settings):
        self.settings.setEnabled(False)
        self.return_button.setEnabled(False)
        self.action.setText("取消导出")
        self.bar.setValue(0)
        self.bar.show()
        self.job = Export(self.chart, path, settings)
        self.job.progress.connect(self.progress)
        self.job.status.connect(self.backend)
        self.job.finished.connect(self.finish)
        self.backend("正在准备音频与画面")
        self.job.start()

    def backend(self, name):
        self.engine = name
        self.status.setText(name)

    def progress(self, fraction):
        self.bar.setValue(round(fraction * 1000))
        if self.job and not self.job.cancel.is_set():
            self.status.setText(f"{self.engine}     {fraction:.1%}")

    def finish(self):
        job, self.job = self.job, None
        self.bar.hide()
        self.settings.setEnabled(True)
        self.return_button.setEnabled(True)
        self.action.setEnabled(True)
        self.action.setText("导出 MP4")
        if isinstance(job.error, InterruptedError):
            self.status.setText("已取消导出")
            self.bar.setValue(0)
        elif job.error:
            self.status.setText("导出失败")
            QMessageBox.warning(self, "导出失败", str(job.error))
        else:
            self.status.setText("已保存   " + job.path)
            QMessageBox.information(self, "视频已保存", job.path)
        job.deleteLater()


class Studio(Stage):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Simple  /  Autoplay")
        self.setMinimumSize(940, 610)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, round(area.width() * 0.9)), min(830, round(area.height() * 0.89)))
        tracks = list(library().values())
        self.picker = Picker(tracks)
        self.gallery = Gallery(tracks)
        self.preview = Preview(tracks)
        self.zoom = QWidget()
        view = QVBoxLayout(self.zoom)
        self.zoomed = Frame()
        view.addWidget(self.zoomed, 1)
        row = QHBoxLayout()
        row.addWidget(button("返回选曲", self.home))
        self.caption = FitLabel(16, True)
        row.addWidget(self.caption, 1)
        row.addWidget(button("导出曲绘", self.picker.export_cover))
        view.addLayout(row)
        for page in (self.picker, self.gallery, self.preview, self.zoom):
            self.addWidget(page)
        self.chart = None
        self.picker.changed.connect(self.select)
        self.picker.browse.connect(self.packs)
        self.gallery.chosen.connect(self.choose)
        self.gallery.back.connect(self.home)
        self.preview.back.connect(self.home)
        self.picker.preview.connect(self.open_preview)
        self.picker.enlarge.connect(self.enlarge)
        QShortcut(QKeySequence("Esc"), self, activated=self.home)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.find)
        self.picker.choose("")
        self.picker.search.setFocus()

    def packs(self):
        self.gallery.highlight(self.picker.pack)
        self.setCurrentWidget(self.gallery)

    def choose(self, key):
        self.picker.choose(key)
        self.home()

    def find(self):
        if self.currentWidget() == self.picker:
            self.picker.search.setFocus()
            self.picker.search.selectAll()

    def select(self, track):
        self.set_cover(track.cover)
        if not self.chart or self.chart.track != track:
            self.chart = Chart(track)
        seconds = int(duration(self.chart))
        time = f"{seconds // 60:02d}:{seconds % 60:02d}" if track.music.exists() else "缺少音频"
        self.picker.stats.setText(f"{time}   /   {len(self.chart.hits):,} 判定")
        self.picker.stats.setToolTip(track.id)

    def enlarge(self):
        self.zoomed.show_image(self.picker.art.pix)
        pix = self.picker.art.pix
        t = self.picker.track
        self.caption.setText(
            f"{t.title}    /    {t.illustrator}     {pix.width()} × {pix.height()}"
        )
        self.setCurrentWidget(self.zoom)

    def open_preview(self):
        if self.picker.track:
            self.setCurrentWidget(self.preview)
            self.preview.load(self.chart)

    def home(self):
        if not self.preview.job:
            self.setCurrentWidget(self.picker)

    def closeEvent(self, event):
        if self.preview.job:
            event.ignore()
            self.preview.job.cancel.set()
            self.preview.job.finished.connect(self.close)
        else:
            super().closeEvent(event)


def launch():
    app = QApplication(sys.argv)
    style(app)
    window = Studio()
    window.show()
    app.exec()
