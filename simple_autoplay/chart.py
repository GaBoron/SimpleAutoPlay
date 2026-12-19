"""Simple library, beat clock, scroll integrals and autoplay events."""

import csv
import json
from bisect import bisect_right
from collections import Counter
from ctypes import c_float
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from .paths import DATA


def rows(name):
    with (DATA / f"Config_{name}.csv").open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def chart_constants():
    try:
        table = rows("RksChartConstants")
    except FileNotFoundError:
        return {}
    constants = {}
    for row in table:
        try:
            value = float(row.get("chartConstant") or "")
        except ValueError:
            continue
        if isfinite(value) and value > 0:
            # A table from a different build may list a different level for the same ID.
            constants[row.get("chartId"), row.get("displayLevel")] = value
    return constants


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artist: str
    difficulty: str
    chapter: str
    music: Path
    cover: Path | None
    charter: str = ""
    illustrator: str = ""
    chapter_title: str = ""
    order: tuple = ()
    constant: float | None = None

    @property
    def song(self):
        return self.id.rsplit("_", 1)[0]

    @property
    def difficulty_label(self):
        if self.constant is None:
            return self.difficulty
        return f"{self.difficulty} ({self.constant:.1f})"

    def matches(self, query):
        fields = (
            self.title,
            self.artist,
            self.charter,
            self.illustrator,
            self.id,
            self.chapter,
            self.chapter_title,
            self.difficulty_label,
        )
        text = " ".join(fields).casefold()
        return all(word in text for word in query.casefold().split())


def library():
    packs = {p["Index"]: p for p in rows("Chapter")}
    songs = {s["MusicName"]: s for s in rows("Music")}
    catalog = {s["ChartPath"]: s for s in rows("Chart")}
    constants = chart_constants()
    covers = {p.stem.split(".")[0]: p for p in (DATA / "covers").glob("*.png")}
    result = {}
    for path in sorted((DATA / "charts").glob("*.json")):
        name, level = path.stem.rsplit("_", 1)
        c = catalog.get(path.stem, {})
        s = songs.get(name, {})
        pack = packs.get(s.get("ChapterIndex"), {})
        result[path.stem] = Track(
            path.stem,
            s.get("Title", name).strip(),
            s.get("Composer", ""),
            (c.get("HardText", level) + " " + c.get("HardNumber", "")).strip(),
            c.get("Chapter", s.get("Chapter", "未收录")),
            DATA / "music" / (name + ".wav"),
            covers.get(s.get("IllustrationPath")),
            c.get("Charter", "").strip(),
            s.get("Illustrator", "").strip(),
            pack.get("ChapterTitle", "未收录"),
            (
                int(pack.get("DisplayIndex", 99999)),
                int(s.get("Order", 99999)),
                name,
                int(c.get("HardIndex", 99999)),
            ),
            constant=constants.get((path.stem, c.get("HardNumber"))),
        )
    return dict(sorted(result.items(), key=lambda item: item[1].order))


class Clock:
    """Tempo segments have beat lengths. Continue the last tempo through the outro."""

    def __init__(self, parameters):
        self.beats, self.times, self.rates = [], [], []
        beat = seconds = 0
        for p in parameters:
            rate = p["a"] / 60
            if rate <= 0 or p.get("type", 0):
                raise ValueError("仅支持分段恒定的正 BPM")
            self.beats.append(beat)
            self.times.append(seconds)
            self.rates.append(rate)
            beat += p["t"]
            seconds += p["t"] / rate

    def seconds(self, beat):
        i = max(0, bisect_right(self.beats, beat) - 1)
        return self.times[i] + (beat - self.beats[i]) / self.rates[i]

    def beat(self, seconds):
        i = max(0, bisect_right(self.times, seconds) - 1)
        return self.beats[i] + (seconds - self.times[i]) * self.rates[i]


class Scroll:
    """Signed area under a velocity curve, relative to spawn unless marked global."""

    def __init__(self, line):
        self.absolute = line.get("is_global", False)
        self.times = []
        self.segments = []
        t = area = 0
        for p in line["parameters"]:
            start, length = p.get("a", 0), p.get("t", 0)
            if p.get("type", 0) not in (0, 1):
                raise ValueError("未知流速曲线")
            end = p.get("b", 0) if p.get("type") else start
            if length > 0:
                self.times.append(t)
                self.segments.append((area, start, (end - start) / (2 * length)))
                area += (start + end) * length / 2
                t += length
        self.times.append(t)
        self.segments.append((area, end, 0))

    def distance(self, beat, spawn):
        t = max(0, beat if self.absolute else beat - spawn)
        i = bisect_right(self.times, t) - 1
        area, v, half_slope = self.segments[i]
        dt = t - self.times[i]
        return area + dt * (v + dt * half_slope)


@dataclass
class Note:
    kind: str
    line: int
    raw: dict
    scroll: Scroll
    spawn: float
    head: float
    end: float
    triggers: tuple

    @property
    def chord_key(self):
        # Both the protobuf field and the product are single precision.
        return int(c_float(c_float(self.head).value * 1000).value)

    @property
    def long(self):
        return self.kind in ("Holds", "Drags")

    @property
    def slide(self):
        return self.kind in ("Slides", "Drags")


def make_note(kind, line, data, scroll):
    positions = data["horizon_positions"]
    long = kind in ("Holds", "Drags")
    if long:
        head = positions[0].get("beat", 0)
        end = positions[-1].get("beat", 0)
    else:
        head = end = data.get("end_beat", 0)
    triggers = ()
    if data.get("can_trigger"):
        # A serialized tick can differ from the matching hit by a few float
        # units. Merge within this note only and retain the actual release.
        beats = [head]
        for t in sorted(x.get("beat", 0) for x in data.get("trigger_beats", [])):
            if t - beats[-1] > 0.0001 and end - t > 0.0001:
                beats.append(t)
        if end - head > 0.0001:
            beats.append(end)
        triggers = tuple(beats)
    return Note(kind, line, data, scroll, data.get("start_beat", 0), head, end, triggers)


class Chart:
    def __init__(self, track, data=None):
        self.track = track
        if data is None:
            data = json.loads((DATA / "charts" / (track.id + ".json")).read_text("utf-8"))
        velocities = data["velocity_line_map"]["velocity_map"]
        self.clock = Clock(velocities["0"]["parameters"])
        scrolls = {k: Scroll(v) for k, v in velocities.items() if k != "0"}
        self.global_control = data.get("global_controls", [{}])[0]
        self.texts = data.get("texts", [])
        self.lines = [
            line
            for key in ("normal_lines", "circle_lines", "flip_lines")
            for line in data.get(key, [])
        ]
        self.flip_start = len(self.lines) - len(data.get("flip_lines", []))
        self.notes = []
        self.events = []
        for i, line in enumerate(self.lines):
            for kind in ("Taps", "Slides", "Holds", "Drags"):
                for raw in line.get(kind, []):
                    scroll = scrolls[str(raw["velocity_line_index"])]
                    note = make_note(kind, i, raw, scroll)
                    self.notes.append(note)
                    for beat in note.triggers:
                        self.events.append((self.clock.seconds(beat), note, beat))
        self.events.sort(key=lambda event: event[0])
        self.hits = [item[0] for item in self.events]
        # The visual grouping pass includes decorative tap and hold heads.
        # Only the separate judgment list is filtered by can_trigger.
        self.chords = Counter(
            n.chord_key for n in self.notes if not n.slide and n.line < self.flip_start
        )
        # One-second bins keep random access cheap when seeking or rendering clips.
        self.bins = {}
        for note in self.notes:
            for sec in range(
                int(self.clock.seconds(note.spawn)), int(self.clock.seconds(note.end)) + 1
            ):
                self.bins.setdefault(sec, []).append(note)

    def score(self, combo):
        total = max(1, len(self.hits))
        return (combo * 10000 // total) * 100 + combo * 100000 // total
