"""Free mode pack gallery and song selector."""

from functools import partial
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from simple_autoplay.chart import rows
from simple_autoplay.paths import DATA, RENDERS

from .interface import (
    CENTER,
    DIM,
    HAND,
    INK,
    LEFT,
    LEVELS,
    MINT,
    PURPLE,
    Action,
    FitLabel,
    asset,
    button,
    copy_icon,
    download_icon,
    font,
    label,
    painter,
    rounded,
    thumb,
)


def group_tracks(tracks, pack="", query=""):
    songs = {}
    for t in tracks:
        if (not pack or t.chapter_title == pack) and t.matches(query):
            songs.setdefault(t.song, []).append(t)
    return list(songs.values())


def song_info(track, tracks):
    """Format the full song, even when a search only shows one of its charts."""
    chapter = track.chapter_title or track.chapter
    number = track.chapter.removeprefix("Chapter")
    if track.chapter.startswith("Chapter") and number.isdigit():
        chapter = f"C{number} {chapter}"
    elif track.chapter.startswith("DLC") and track.chapter != chapter:
        chapter = f"{track.chapter} {chapter}"
    sections = [
        track.title,
        f"曲师：{track.artist or '—'}\n曲绘：{track.illustrator or '—'}\n章节：{chapter or '—'}",
    ]
    # The library is in ascending HardIndex order. List the hardest chart first.
    sections.extend(
        f"难度：{t.difficulty_label}\n谱师：{t.charter or '—'}"
        for t in reversed(tracks)
        if t.song == track.song
    )
    return "\n\n".join(sections).replace("\xa0", " ")


class CopySongButton(QPushButton):
    def __init__(self, tracks):
        super().__init__("复制歌曲信息")
        self.tracks = tracks
        self.setCursor(HAND)
        self.setIcon(copy_icon())
        self.setMinimumWidth(self.sizeHint().width())
        self.clicked.connect(self.copy)
        self.reset_timer = QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.timeout.connect(self.reset_text)
        self.set_song(None)

    def set_song(self, track):
        self.reset_text()
        self.info = song_info(track, self.tracks) if track else ""
        self.setEnabled(bool(self.info))
        self.setToolTip(self.info)

    def reset_text(self):
        self.reset_timer.stop()
        self.setText("复制歌曲信息")

    def copy(self):
        QApplication.clipboard().setText(self.info)
        self.setText("已复制")
        self.reset_timer.start(1600)


def save_cover(source, dest):
    if not source:
        raise ValueError("这首曲目没有附带曲绘。")
    target = Path(dest)
    if target.suffix.lower() != ".png":
        raise ValueError("请使用 PNG 扩展名。")
    data = source.read_bytes()
    with target.open("xb") as stream:
        stream.write(data)


class SongRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, 86)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHints(p.RenderHint.Antialiasing | p.RenderHint.SmoothPixmapTransform)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        song = index.data(Qt.ItemDataRole.UserRole)
        t = song[-1]
        r = option.rect.adjusted(32, 4, -10, -4)
        p.setPen(Qt.PenStyle.NoPen)
        if selected:
            p.setBrush(QColor(82, 88, 141, 38))
            p.drawRoundedRect(r.translated(3, 4), 17, 17)
        p.setBrush(QColor(255, 255, 255, 250 if selected else 193 if hover else 112))
        if selected and option.state & QStyle.StateFlag.State_HasFocus:
            p.setPen(QPen(QColor(PURPLE), 1.4))
        p.drawRoundedRect(r, 17, 17)
        y = r.center().y()
        p.setPen(QPen(QColor(118, 126, 163, 68), 1.2))
        p.drawLine(14, y - 45, 14, y + 45)
        if selected:
            p.drawLine(14, y, 32, y)
            p.drawPixmap(QRect(4, y - 10, 20, 20), asset("MiddleLineHead"))
        else:
            p.setBrush(QColor("white"))
            p.drawEllipse(10, y - 4, 8, 8)
        rounded(p, QRect(41, y - 30, 90, 60), thumb(t.cover), 11)
        x = 146
        w = r.right() - x - 10
        for title, size, bold, dy, color in (
            (t.title, 16, True, -14, INK),
            (t.artist or "未收录", 13, False, 13, DIM),
        ):
            p.setFont(font(size, bold))
            p.setPen(QColor(color))
            text = p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, w)
            p.drawText(QRect(x, y + dy - 13, w, 26), LEFT, text)
        p.restore()


class Pack(QPushButton):
    def __init__(self, title, subtitle, count, art, active, choose):
        super().__init__(title)
        self.subtitle = subtitle
        self.count = count
        self.art = thumb(art)
        self.active = active
        self.clicked.connect(choose)
        self.setCursor(HAND)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def paintEvent(self, event):
        p = painter(self)
        r = self.rect().adjusted(3, 3, -3, -3)
        if self.art.isNull():
            p.setBrush(QColor("#a1acc6"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, 14, 14)
            p.drawPixmap(QRect(r.right() - 136, -7, 125, 125), asset("ring"))
        else:
            rounded(p, r, self.art, 14)
        shade = QLinearGradient(0, 0, 0, self.height())
        shade.setColorAt(0, QColor(23, 26, 53, 20))
        shade.setColorAt(1, QColor(21, 24, 50, 214))
        p.setBrush(shade)
        p.setPen(
            QPen(QColor(MINT), 4)
            if self.active or self.hasFocus() or self.underMouse()
            else Qt.PenStyle.NoPen
        )
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QColor("white"))
        p.setFont(font(23, True, True))
        p.drawText(
            r.adjusted(19, 0, -10, -39),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            self.text(),
        )
        p.setFont(font(14, True))
        p.drawText(
            r.adjusted(19, 0, -12, -14),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            self.subtitle,
        )
        p.drawText(
            r.adjusted(0, 0, -17, -14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
            f"{self.count} 首",
        )


class Gallery(QWidget):
    chosen = Signal(str)
    back = Signal()

    def __init__(self, tracks):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 24, 40, 32)
        heading = QHBoxLayout()
        heading.addWidget(button("返回选曲", lambda: self.back.emit()))
        heading.addStretch()
        heading.addWidget(label("选择曲包", 26, True, serif=True))
        heading.addStretch()
        heading.addWidget(label(f"{len(tracks)} 张谱面", 14, True, DIM))
        layout.addLayout(heading)
        layout.addSpacing(12)
        grid = QGridLayout()
        grid.setSpacing(14)
        layout.addLayout(grid, 1)
        packs = {r["ChapterTitle"]: r for r in rows("Chapter")}
        self.tiles = {}
        for j, key in enumerate(dict.fromkeys([""] + [t.chapter_title for t in tracks])):
            info = packs.get(key, {})
            path = DATA / "covers" / (info.get("IllustrationPath", "") + ".png")
            art = path if path.is_file() else tracks[0].cover if not key else None
            tile = Pack(
                key or "全部曲包",
                info.get("ChapterSubTitle", "Extra" if key else "All music"),
                len(group_tracks(tracks, key)),
                art,
                False,
                lambda checked=False, name=key: self.chosen.emit(name),
            )
            tile.setToolTip(info.get("ChapterShortInfo", ""))
            self.tiles[key] = tile
            grid.addWidget(tile, j // 4, j % 4)

    def highlight(self, key):
        for title, tile in self.tiles.items():
            tile.active = title == key
            tile.update()


class Artwork(QPushButton):
    def __init__(self):
        super().__init__()
        self.pix = QPixmap()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setCursor(HAND)
        self.setAccessibleName("查看完整曲绘")

    def paintEvent(self, event):
        p = painter(self)
        for name in ("sineCurveHorizontal1", "sineCurveHorizontal2"):
            p.drawPixmap(QRect(-25, self.height() // 2 - 37, self.width() + 50, 74), asset(name))
        if self.pix.isNull():
            p.setPen(QColor(DIM))
            p.drawText(self.rect(), CENTER, "暂无曲绘")
            return
        size = self.pix.size().scaled(
            self.width() - 92, self.height() - 38, Qt.AspectRatioMode.KeepAspectRatio
        )
        rect = QRect(0, 0, size.width(), size.height())
        rect.moveCenter(self.rect().center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(68, 75, 118, 42))
        p.drawRoundedRect(rect.translated(9, 9), 16, 16)
        p.setBrush(QColor(255, 255, 255, 228))
        p.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 18, 18)
        rounded(p, rect, self.pix, 15)
        if self.hasFocus() or self.underMouse():
            p.setPen(QPen(QColor(MINT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 18, 18)


class Picker(QWidget):
    browse = Signal()
    changed = Signal(object)
    preview = Signal()
    enlarge = Signal()

    def __init__(self, tracks):
        super().__init__()
        self.tracks = tracks
        self.pack = ""
        self.preferred = "CL"
        self.track = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 23, 32, 25)
        layout.setSpacing(30)
        column = QVBoxLayout()
        column.setSpacing(12)
        head = QHBoxLayout()
        self.pack_button = button("全部曲包", lambda: self.browse.emit())
        self.pack_button.setIcon(QIcon(asset("ChapterIndexBackground")))
        self.pack_button.setIconSize(QSize(38, 43))
        self.pack_button.setFont(font(22, True, True))
        self.pack_button.setStyleSheet(
            "QPushButton{background:transparent;padding:0 6px;border:1px solid transparent} QPushButton:hover,QPushButton:focus{background:rgba(255,255,255,185);border-color:#adb9d6}"
        )
        self.pack_button.setToolTip("切换曲包")
        self.pack_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        head.addWidget(self.pack_button)
        head.addStretch()
        self.count = label("", 14, True, DIM)
        head.addWidget(self.count)
        head.addSpacing(10)
        column.addLayout(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索曲名、曲师、谱师或难度")
        self.search.addAction(
            QIcon(asset("SearchIcon", DIM)), QLineEdit.ActionPosition.LeadingPosition
        )
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(44)
        self.search.textChanged.connect(self.filter)
        column.addWidget(self.search)
        self.list = QListWidget()
        self.list.setMouseTracking(True)
        self.search.returnPressed.connect(self.list.setFocus)
        self.list.setCursor(HAND)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(36)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegate(SongRow(self.list))
        self.list.currentItemChanged.connect(self.select_song)
        self.list.itemActivated.connect(lambda _: self.preview.emit())
        column.addWidget(self.list, 1)
        layout.addLayout(column, 36)
        self.empty = label("没有匹配的曲目", 22, True, DIM)
        self.empty.setAlignment(CENTER)
        layout.addWidget(self.empty, 64)
        self.info = QWidget()
        layout.addWidget(self.info, 64)
        content = QVBoxLayout(self.info)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(10)
        top = QHBoxLayout()
        self.chapter = label("", 21, True, INK, True)
        self.sub = label("", 14, True, DIM)
        top.addWidget(self.chapter)
        top.addSpacing(7)
        top.addWidget(self.sub)
        top.addStretch()
        self.copy_info = CopySongButton(tracks)
        top.addWidget(self.copy_info)
        self.download = button("导出曲绘", self.export_cover)
        self.download.setIcon(download_icon())
        top.addWidget(self.download)
        content.addLayout(top)
        self.art = Artwork()
        self.art.clicked.connect(lambda: self.enlarge.emit())
        content.addWidget(self.art, 1)
        song = QHBoxLayout()
        text = QVBoxLayout()
        self.title = FitLabel(32, True)
        self.composer = FitLabel(18, False, DIM)
        text.addWidget(self.title)
        by = QHBoxLayout()
        accent = QLabel()
        accent.setFixedSize(5, 22)
        accent.setStyleSheet("background:#55ccc7")
        by.addWidget(accent)
        by.addSpacing(3)
        by.addWidget(self.composer)
        text.addLayout(by)
        song.addLayout(text, 1)
        self.stats = label("", 15, True, DIM)
        self.stats.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        song.addWidget(self.stats)
        content.addLayout(song)
        self.levels = QHBoxLayout()
        self.levels.setSpacing(9)
        content.addLayout(self.levels)
        footer = QHBoxLayout()
        credits = QVBoxLayout()
        self.illust = FitLabel(14, False, DIM)
        self.charter = FitLabel(14, False, DIM)
        credits.addWidget(self.illust)
        credits.addWidget(self.charter)
        footer.addLayout(credits, 1)
        footer.addWidget(Action("预览与导出", lambda: self.preview.emit()))
        content.addLayout(footer)

    def choose(self, key):
        self.pack = key
        self.pack_button.setText(" " + (key or "全部曲包") + "  ﹀")
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filter()

    def filter(self):
        songs = group_tracks(self.tracks, self.pack, self.search.text())
        self.count.setText(f"{len(songs)} 首   /   {sum(map(len, songs))} 谱面")
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for i, song in enumerate(songs):
            t = song[0]
            if self.track and t.song == self.track.song:
                row = i
            item = QListWidgetItem(t.title)
            item.setData(Qt.ItemDataRole.UserRole, song)
            item.setToolTip(
                f"{t.chapter_title}   {t.title}\n{t.artist}\n"
                + "    ".join(x.difficulty_label for x in song)
            )
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.info.setVisible(bool(songs))
        self.empty.setVisible(not songs)
        if songs:
            self.list.setCurrentRow(row)
        else:
            self.track = None
            self.copy_info.set_song(None)

    def select_song(self, item):
        if not item:
            return
        song = item.data(Qt.ItemDataRole.UserRole)
        t = song[0]
        self.chapter.setText(t.chapter_title)
        self.sub.setText(t.chapter if t.chapter != t.chapter_title else "")
        self.copy_info.set_song(t)
        if not self.track or self.track.cover != t.cover:
            self.art.pix = QPixmap(str(t.cover)) if t.cover else QPixmap()
        self.art.setEnabled(bool(t.cover))
        self.art.update()
        self.download.setEnabled(bool(t.cover))
        self.download.setToolTip(
            f"PNG   {self.art.pix.width()} × {self.art.pix.height()}" if t.cover else "暂无曲绘"
        )
        self.title.setText(t.title)
        self.composer.setText(t.artist or "未提供曲师信息")
        self.illust.setText("曲绘    " + (t.illustrator or "—"))
        while self.levels.count():
            widget = self.levels.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.buttons = {}
        for t in song:
            key = t.difficulty.split()[0]
            tint = LEVELS.get(key, PURPLE)
            b = button(t.difficulty_label, partial(self.select_chart, t, True))
            b.setFont(font(16, True))
            b.setToolTip(t.id + "   " + t.charter)
            b.setCheckable(True)
            b.setStyleSheet(f"""QPushButton{{color:{tint};padding:7px 13px;background:rgba(255,255,255,205);border:1px solid {tint};border-radius:8px;}}
             QPushButton:checked{{color:white;background:{tint};}} QPushButton:hover,QPushButton:focus{{border:2px solid {INK};}}""")
            self.levels.addWidget(b)
            self.buttons[t.id] = b
        self.levels.addStretch()
        self.select_chart(
            next((x for x in song if x.difficulty.split()[0] == self.preferred), song[-1])
        )

    def select_chart(self, track, remember=False):
        if remember:
            self.preferred = track.difficulty.split()[0]
        self.track = track
        self.charter.setText("谱师    " + (track.charter or "—"))
        for key, b in self.buttons.items():
            b.setChecked(key == track.id)
        self.changed.emit(track)

    def export_cover(self):
        track = self.track
        RENDERS.mkdir(exist_ok=True)
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "导出原尺寸曲绘",
            str(RENDERS / (track.song + ".png")),
            "PNG (*.png)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        try:
            save_cover(track.cover, filename)
        except FileExistsError:
            QMessageBox.warning(self, "文件已存在", "请另选文件名，原图已保留。")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "无法导出曲绘", str(error))
        else:
            QMessageBox.information(self, "曲绘已保存", filename)
