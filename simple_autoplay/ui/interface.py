"""Visual building blocks shared by selection and export."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
)

from simple_autoplay.paths import DATA

ART = DATA / "scene"
INK = "#2d3044"
DIM = "#62667e"
PURPLE = "#555b91"
MINT = "#4fcfca"
LEVELS = {"SP": "#388c8c", "CM": "#4776b6", "CL": "#7c62bb", "OL": "#bb499f"}
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
HAND = Qt.CursorShape.PointingHandCursor
SMOOTH = Qt.TransformationMode.SmoothTransformation

STYLE = """
QWidget {color:#2d3044;}
QPushButton,QLineEdit,QComboBox {
  background:rgba(255,255,255,195);border:1px solid rgba(255,255,255,180);
  border-radius:10px;padding:7px 13px;min-height:22px;
}
QLineEdit,QComboBox {selection-background-color:#686d9b;}
QPushButton:hover,QComboBox:hover {background:white;color:#464d86;border-color:#9da5c5;}
QPushButton:pressed {background:#dce8f1;}
QPushButton:disabled {color:#87889b;background:rgba(235,237,245,180);}
QPushButton:focus,QLineEdit:focus,QComboBox:focus {border-color:#656f9a;}
QComboBox::drop-down {border:none;width:23px;}
QComboBox {padding-right:26px;}
QComboBox QLineEdit {background:transparent;border:none;padding:0;}
QComboBox QAbstractItemView {background:white;color:#34354a;selection-background-color:#dee9f5;selection-color:#34354a;outline:none;}
QListWidget {border:none;background:transparent;outline:none;}
QScrollBar:vertical {background:transparent;width:6px;margin:0;}
QScrollBar::handle:vertical {background:#b1b6d0;min-height:30px;border-radius:3px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none;}
QSlider::groove:horizontal {height:5px;background:#cccfdf;border-radius:2px;}
QSlider::sub-page:horizontal {background:#5fbfbc;border-radius:2px;}
QSlider::handle:horizontal {background:#fff;border:3px solid #586594;width:12px;margin:-7px 0;border-radius:9px;}
QSlider:focus::handle:horizontal {border-color:#269995;}
QProgressBar {background:#d7dcec;border:none;border-radius:3px;}
QProgressBar::chunk {background:#49b6b4;border-radius:3px;}
QToolTip {background:white;color:#313449;padding:5px;border:1px solid #d1d5e2;}
"""


def font(size=15, bold=False, serif=False):
    result = QFont()
    result.setFamilies(
        [
            "Source Han Serif SC" if serif else "Comfortaa",
            "Source Han Sans CN",
            "Source Han Sans JP",
            "Microsoft YaHei UI",
        ]
    )
    result.setPixelSize(size)
    result.setBold(bold)
    return result


def style(app):
    app.setStyle("Fusion")
    for path in ART.glob("*.font"):
        QFontDatabase.addApplicationFontFromData(path.read_bytes())
    app.setFont(font())
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(asset("MiddleLineHead")))


@lru_cache(maxsize=24)
def asset(name, tint=None):
    image = QPixmap(str(ART / (name + ".png")))
    if tint and not image.isNull():
        p = QPainter(image)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(image.rect(), QColor(tint))
        p.end()
    return image


def label(text="", size=15, bold=False, color=INK, serif=False):
    obj = QLabel(text)
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setFont(font(size, bold, serif))
    obj.setStyleSheet(f"color:{color};")
    return obj


class FitLabel(QLabel):
    """Keep long credits and titles within their column, with a full tooltip."""

    def __init__(self, size=15, bold=False, color=INK):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFont(font(size, bold))
        self.setStyleSheet(f"color:{color}")
        self.setFixedHeight(self.fontMetrics().height() + 5)

    def setText(self, text):
        self.setTextFormat(Qt.TextFormat.PlainText)
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(self.palette().windowText().color())
        f = self.font()
        while f.pixelSize() > 14 and p.fontMetrics().horizontalAdvance(self.text()) > self.width():
            f.setPixelSize(f.pixelSize() - 1)
            p.setFont(f)
        p.drawText(
            self.rect(),
            LEFT,
            p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width()),
        )


class Choice(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = painter(self)
        p.setPen(QPen(QColor(DIM), 1.5))
        x, y = self.width() - 17, self.height() // 2
        p.drawLine(x - 5, y - 2, x, y + 3)
        p.drawLine(x, y + 3, x + 5, y - 2)


def copy_icon():
    pix = QPixmap(40, 40)
    pix.fill(Qt.GlobalColor.transparent)
    p = painter(pix)
    p.setPen(QPen(QColor(INK), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawRoundedRect(13, 12, 21, 24, 4, 4)
    path = QPainterPath()
    path.moveTo(6, 27)
    path.lineTo(6, 8)
    path.quadTo(6, 4, 10, 4)
    path.lineTo(26, 4)
    p.drawPath(path)
    p.end()
    return QIcon(pix)


def download_icon():
    pix = QPixmap(40, 40)
    pix.fill(Qt.GlobalColor.transparent)
    p = painter(pix)
    p.setPen(QPen(QColor(INK), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(20, 4, 20, 26)
    p.drawLine(11, 17, 20, 26)
    p.drawLine(20, 26, 29, 17)
    p.drawLine(5, 26, 5, 34)
    p.drawLine(5, 34, 35, 34)
    p.drawLine(35, 34, 35, 26)
    p.end()
    return QIcon(pix)


def button(text, slot, icon=None):
    obj = QPushButton(text)
    obj.setCursor(HAND)
    obj.clicked.connect(slot)
    if icon:
        obj.setIcon(QIcon(asset(icon)))
        obj.setIconSize(QSize(19, 19))
    return obj


class Action(QPushButton):
    """Double-chevron action from the game's start panel."""

    def __init__(self, text, slot):
        super().__init__(text)
        self.clicked.connect(slot)
        self.setFixedSize(219, 68)
        self.setCursor(HAND)
        self.setFont(font(23, True))

    def paintEvent(self, event):
        p = painter(self)
        active = self.underMouse() or self.hasFocus()
        p.setOpacity(1 if self.isEnabled() else 0.45)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 220 if active else 148))
        p.drawRoundedRect(self.rect(), 14, 14)
        if self.hasFocus():
            p.setPen(QPen(QColor(PURPLE), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
        arrow = asset("1@2x", "#55d8cf" if active else "#80e5df")
        for x in [10, 38]:
            p.drawPixmap(QRect(x + 4 * active, 7, 33, 54), arrow)
        p.setPen(QColor(PURPLE if active else INK))
        p.drawText(self.rect().adjusted(68, 0, -5, 0), CENTER, self.text())


def painter(widget):
    p = QPainter(widget)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return p


def rounded(p, box, pix, radius=10):
    if pix.isNull():
        p.fillRect(box, QColor("#d8dcea"))
        return
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(box), radius, radius)
    p.save()
    p.setClipPath(clip)
    source = QRectF(pix.rect())
    aspect = box.width() / box.height()
    if pix.width() / pix.height() > aspect:
        source.setWidth(pix.height() * aspect)
    else:
        source.setHeight(pix.width() / aspect)
    source.moveCenter(QRectF(pix.rect()).center())
    p.drawPixmap(QRectF(box), pix, source)
    p.restore()


@lru_cache(maxsize=64)
def thumb(path):
    if not path:
        return QPixmap()
    return QPixmap(str(path)).scaled(480, 360, Qt.AspectRatioMode.KeepAspectRatio, SMOOTH)


@lru_cache(maxsize=5)
def backdrop(path: Path):
    if not path:
        return QPixmap()
    with Image.open(path) as cover:
        image = cover.convert("RGB")
    image = ImageOps.fit(image, (240, 150)).filter(ImageFilter.GaussianBlur(14))
    data = QImage(image.tobytes(), 240, 150, 720, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(data.copy())


class Stage(QStackedWidget):
    background = None

    def set_cover(self, path):
        self.background = backdrop(path)
        self.update()

    def paintEvent(self, event):
        p = painter(self)
        p.fillRect(self.rect(), QColor("#ebedf8"))
        if self.background:
            p.drawPixmap(self.rect(), self.background)
        wash = QLinearGradient(0, 0, self.width() * 0.35, self.height())
        wash.setColorAt(0, QColor(251, 251, 255, 202))
        wash.setColorAt(0.55, QColor(249, 249, 255, 179))
        wash.setColorAt(1, QColor(255, 255, 255, 240))
        p.fillRect(self.rect(), wash)
