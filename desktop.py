"""Local desktop chart picker, timeline preview and cancellable export."""

import subprocess
import tkinter as tk
import traceback
import wave
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Thread
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk

from chart import ROOT, Chart, library
from render import ASPECTS, Renderer, aspect_ratio
from video import RATE, encode
from video import audio as read_audio

INK = "#122839"
MUTED = "#526b7d"
ACCENT = "#006d80"
PAPER = "#eff4f7"
WHITE = "#ffffff"
FONT = "Microsoft YaHei UI"


def label(parent, text="", size=10, color=INK, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        font=(FONT, size, "bold" if bold else "normal"),
        bg=parent["bg"],
        fg=color,
        anchor="w",
        **kw,
    )


def stamp(seconds):
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"


class Studio:
    def __init__(self, root):
        self.root = root
        root.title("Simple  /  Auto Play")
        root.configure(bg=PAPER)
        self.tracks = library()
        self.events = SimpleQueue()
        self.cancel = Event()
        self.running = False
        self.pending = None
        self.music = None
        self.chart = None
        self.thumb = None
        self.preview = None
        root.option_add("*Font", (FONT, 10))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(
            "Treeview",
            font=(FONT, 10),
            rowheight=32,
            background=WHITE,
            fieldbackground=WHITE,
            borderwidth=0,
            foreground=INK,
        )
        style.map(
            "Treeview", background=[("selected", "#d2edf2")], foreground=[("selected", ACCENT)]
        )
        style.configure("TCheckbutton", background=PAPER)
        style.configure("TScale", background=PAPER, troughcolor="#ccdce2")
        style.configure("TProgressbar", background=ACCENT, troughcolor="#d7e3e8")
        self.build_browser()
        right = tk.Frame(root, bg=PAPER, padx=22, pady=16)
        right.pack(side="left", fill="both", expand=True)
        self.build_preview(right)
        self.build_options(right)
        self.build_export(right)
        self.filter()
        self.select()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def build_browser(self):
        sidebar = tk.Frame(self.root, bg=WHITE, padx=16, pady=16)
        sidebar.pack(side="left", fill="y")
        self.count = label(sidebar, size=15, bold=True)
        self.count.pack(fill="x")
        label(sidebar, "搜索曲名、作者、难度或谱面 ID", 9, MUTED).pack(fill="x", pady=(10, 4))
        self.query = tk.StringVar()
        entry = ttk.Entry(sidebar, textvariable=self.query)
        entry.pack(fill="x", ipady=4, pady=(0, 8))
        self.query.trace_add("write", self.filter)
        self.table = ttk.Treeview(
            sidebar, columns=("title", "level"), show="headings", selectmode="browse"
        )
        for key, title, w in (("title", "曲目", 190), ("level", "难度", 82)):
            self.table.column(key, width=w, stretch=False)
            self.table.heading(key, text=title, anchor="w")
        bar = ttk.Scrollbar(sidebar, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.select)

    def build_preview(self, parent):
        info = tk.Frame(parent, bg=PAPER)
        info.pack(fill="x", pady=(0, 12))
        self.cover = label(info)
        self.cover.pack(side="left", padx=(0, 12))
        self.title = label(info, size=14, bold=True, width=42)
        self.title.pack(fill="x")
        self.detail = label(info, size=9, color=MUTED, width=56)
        self.detail.pack(fill="x")
        self.stage = tk.Label(parent, bg=PAPER, borderwidth=0)
        self.stage.pack()
        timeline = tk.Frame(parent, bg=PAPER)
        timeline.pack(fill="x", pady=8)
        self.time = label(timeline, size=9, color=MUTED, width=19)
        self.time.pack(side="right", padx=(8, 0))
        self.slider = ttk.Scale(timeline, from_=0, to=1, command=self.schedule)
        ttk.Button(
            timeline,
            text="设为起点",
            command=lambda: self.fields["start"].set(f"{self.slider.get():.3f}"),
        ).pack(side="right", padx=4)
        self.slider.pack(side="left", fill="x", expand=True)

    def build_options(self, parent):
        box = tk.Frame(parent, bg=PAPER)
        box.pack(fill="x")
        self.fields = {}
        for i, (key, title, options, default) in enumerate(
            [
                ("height", "分辨率", ("540p", "720p", "1080p", "1440p", "2160p"), "1080p"),
                ("fps", "帧率", ("30", "60", "120"), "60"),
                ("speed", "流速", ("0.5", "0.75", "1", "1.2", "1.25", "1.5", "2"), "1"),
                ("volume", "打击音", ("0%", "15%", "30%", "45%", "60%", "80%"), "30%"),
                ("start", "起点（秒）", None, "0"),
                ("length", "时长（秒）", None, ""),
            ]
        ):
            label(box, title, 9, MUTED).grid(row=0, column=i, sticky="w")
            var = tk.StringVar(value=default)
            self.fields[key] = var
            if options:
                widget = ttk.Combobox(
                    box, values=options, textvariable=var, width=8, state="readonly"
                )
            else:
                widget = ttk.Entry(box, textvariable=var, width=9)
            box.columnconfigure(i, weight=1)
            widget.grid(row=1, column=i, padx=(0, 6), pady=4, sticky="ew")
        self.fields["speed"].trace_add("write", self.schedule)
        self.hud = tk.BooleanVar(value=True)
        ttk.Checkbutton(box, text="显示游戏界面", variable=self.hud, command=self.schedule).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=5
        )
        self.music_button = ttk.Button(box, text="选择音频", command=self.choose_music)
        self.music_button.grid(row=2, column=2, columnspan=2, sticky="w")
        label(box, "画幅", 9, MUTED).grid(row=2, column=4, sticky="e", padx=6)
        self.aspect = tk.StringVar(value=ASPECTS[0])
        ttk.Combobox(box, values=ASPECTS, textvariable=self.aspect, width=10).grid(
            row=2, column=5, sticky="ew", padx=(0, 6)
        )
        self.aspect.trace_add("write", self.schedule)

    def build_export(self, parent):
        bottom = tk.Frame(parent, bg=PAPER)
        bottom.pack(fill="x", pady=(8, 0))
        self.action = tk.Button(
            bottom,
            text="导出 MP4",
            command=self.export,
            bg=ACCENT,
            fg=WHITE,
            font=(FONT, 11, "bold"),
            width=13,
            activebackground="#005467",
            activeforeground=WHITE,
            relief="flat",
            pady=8,
        )
        self.action.pack(side="right", padx=(14, 0))
        self.status = label(bottom, "拖动时间轴预览画面", 9, MUTED, width=50)
        self.status.pack(fill="x")
        self.bar = ttk.Progressbar(bottom, maximum=1)
        self.bar.pack(fill="x", pady=(6, 0))

    def filter(self, *_):
        needle = self.query.get().casefold().strip()
        self.table.delete(*self.table.get_children())
        for key, t in self.tracks.items():
            if needle in f"{key} {t.title} {t.artist} {t.difficulty} {t.chapter}".casefold():
                self.table.insert("", "end", iid=key, values=(t.title, t.difficulty))
        self.count.configure(text=f"谱面库   {len(self.table.get_children())}")
        if self.table.get_children():
            self.table.selection_set(self.table.get_children()[0])
        elif not self.running:
            self.status.configure(text="没有匹配的谱面，请调整搜索条件")

    def select(self, *_):
        if not self.table.selection():
            return
        track = self.tracks[self.table.selection()[0]]
        if self.chart and track == self.chart.track:
            return
        if not self.running:
            self.status.configure(text="拖动时间轴预览画面")
        self.chart = Chart(track)
        self.renderer = Renderer(self.chart, 360)
        self.title.configure(text=f"{track.title}    {track.difficulty}")
        self.music = None
        self.music_button.configure(text="替换音频" if track.music.exists() else "请补充音频")
        if track.music.exists():
            with wave.open(str(track.music)) as audio:
                self.duration = audio.getnframes() / audio.getframerate()
        else:
            self.duration = self.chart.hits[-1] + 1
        self.detail.configure(text=f"{track.artist}    {track.id}    {len(self.chart.hits)} 次判定")
        self.thumb = None
        if track.cover:
            with Image.open(track.cover) as img:
                self.thumb = ImageTk.PhotoImage(ImageOps.fit(img, (88, 52)))
        self.cover.configure(image=self.thumb or "")
        self.original_duration = self.duration
        self.slider.configure(to=self.duration)
        self.slider.set(self.chart.hits[len(self.chart.hits) // 3])
        self.schedule()

    def choose_music(self):
        if self.music and self.chart.track.music.exists():
            self.music = None
            self.music_button.configure(text="替换音频")
            self.duration = self.original_duration
            self.slider.configure(to=self.duration)
            self.status.configure(text="已恢复原曲")
            self.schedule()
            return
        path = filedialog.askopenfilename(
            title="选择与谱面对齐的音频",
            filetypes=[("音频", "*.wav *.mp3 *.flac *.ogg *.m4a"), ("所有文件", "*.*")],
        )
        if path:
            try:
                self.duration = len(read_audio(self.chart, path, 0)) / RATE
            except (OSError, ValueError, subprocess.CalledProcessError):
                messagebox.showerror("读取失败", "无法解码这段音频，请换一个文件。")
                return
            self.slider.configure(to=self.duration)
            self.schedule()
            self.music = path
            self.music_button.configure(
                text="恢复原曲" if self.chart.track.music.exists() else "重新选择音频"
            )
            self.status.configure(text=Path(path).name)

    def schedule(self, *_):
        if self.pending:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after(15, self.draw)

    def draw(self):
        self.pending = None
        t = self.slider.get()
        self.time.configure(text=f"{stamp(t)} / {stamp(self.duration)}")
        if self.aspect.get() != self.renderer.aspect:
            try:
                aspect = self.aspect.get()
                height = min(360, round(640 / aspect_ratio(aspect)))
                self.renderer = Renderer(self.chart, height, aspect=aspect)
            except ValueError:
                return
        self.renderer.speed = float(self.fields["speed"].get())
        self.renderer.hud = self.hud.get()
        frame = self.renderer.frame(t, self.duration)
        self.preview = ImageTk.PhotoImage(Image.fromarray(frame[:, :, 2::-1]))
        self.stage.configure(image=self.preview)

    def export(self):
        if self.running:
            self.cancel.set()
            return
        if not self.table.selection():
            self.status.configure(text="请先选择谱面")
            return
        try:
            aspect_ratio(self.aspect.get())
        except ValueError as exc:
            messagebox.showerror("画幅格式", str(exc))
            return
        track = self.chart.track
        if not self.music and not track.music.exists():
            self.choose_music()
            if not self.music:
                return
        values = {key: v.get().strip() for key, v in self.fields.items()}
        try:
            settings = {
                "height": int(values["height"][:-1]),
                "aspect": self.aspect.get(),
                "fps": int(values["fps"]),
                "speed": float(values["speed"]),
                "volume": int(values["volume"][:-1]) / 100,
                "start": float(values["start"] or 0),
                "length": float(values["length"]) if values["length"] else None,
                "music": self.music,
                "hud": self.hud.get(),
            }
        except ValueError:
            messagebox.showerror("时间格式", "请用秒数填写起点和时长。")
            return
        folder = ROOT / "renders"
        folder.mkdir(exist_ok=True)
        path = filedialog.asksaveasfilename(
            initialdir=folder,
            initialfile=track.id + ".mp4",
            defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4")],
            confirmoverwrite=False,
        )
        if not path:
            return
        if Path(path).exists():
            messagebox.showerror("文件已存在", "请选择新的文件名，以保留原视频。")
            return
        self.cancel.clear()
        self.running = True
        self.bar["value"] = 0
        self.action.configure(text="取消导出")
        self.status.configure(text=f"准备导出 {track.id}")
        Thread(target=self.worker, args=(self.chart, path, settings)).start()

    def worker(self, chart, path, settings):
        try:
            encode(
                chart,
                path,
                progress=lambda p: self.events.put(("progress", p, chart.track.id)),
                cancel=self.cancel,
                **settings,
            )
            self.events.put(("done", path, None))
        except InterruptedError:
            self.events.put(("cancel", "导出已取消", None))
        except Exception as exc:  # noqa: BLE001 - propagate worker failures to the UI
            traceback.print_exc()
            self.events.put(("error", str(exc), None))

    def poll(self):
        while not self.events.empty():
            kind, val, name = self.events.get()
            if kind == "progress":
                self.status.configure(text=f"正在导出 {name}    {val:.1%}")
                self.bar["value"] = val
                continue
            self.running = False
            self.action.configure(text="导出 MP4")
            self.status.configure(
                text={"done": "视频已保存", "cancel": val, "error": "导出失败"}[kind]
            )
            if kind == "done":
                messagebox.showinfo("视频已保存", val)
            if kind == "error":
                messagebox.showerror("导出失败", val)
        self.root.after(100, self.poll)

    def close(self):
        self.cancel.set()
        self.root.destroy()


def launch():
    root = tk.Tk()
    Studio(root)
    root.mainloop()
