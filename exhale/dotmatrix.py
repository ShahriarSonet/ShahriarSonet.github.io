"""
Dot-matrix drawing helpers for Slow PC Helper's retro monochrome look.

An original 5x7 pixel font rendered as round dots on a Tk canvas, plus a
dotted ring gauge and a dotted progress bar. No font files are needed.
"""

from __future__ import annotations

import math
import tkinter as tk

# Each glyph is 7 rows; '#' is a lit dot. Glyphs may be narrower than 5.
_GLYPHS = {
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["###..", "#..#.", "#...#", "#...#", "#...#", "#..#.", "###.."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": ["###", ".#.", ".#.", ".#.", ".#.", ".#.", "###"],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "#.#.#", ".#.#."],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    ".": [".", ".", ".", ".", ".", ".", "#"],
    ",": ["..", "..", "..", "..", "..", ".#", "#."],
    ":": [".", ".", "#", ".", ".", "#", "."],
    "'": ["#", "#", ".", ".", ".", ".", "."],
    "!": ["#", "#", "#", "#", "#", ".", "#"],
    "-": ["...", "...", "...", "###", "...", "...", "..."],
    "+": [".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."],
    "/": ["....#", "....#", "...#.", "..#..", ".#...", "#....", "#...."],
    "%": ["##..#", "##..#", "...#.", "..#..", ".#...", "#..##", "#..##"],
    "(": ["..#", ".#.", "#..", "#..", "#..", ".#.", "..#"],
    ")": ["#..", ".#.", "..#", "..#", "..#", ".#.", "#.."],
    "?": [".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."],
    ">": [".....", "..#..", "...#.", "#####", "...#.", "..#..", "....."],
    "<": [".....", "..#..", ".#...", "#####", ".#...", "..#..", "....."],
    "*": [".....", "#.#.#", ".###.", "#####", ".###.", "#.#.#", "....."],
    " ": ["..", "..", "..", "..", "..", "..", ".."],
}
_ALIASES = {"→": ">", "←": "<", "–": "-", "—": "-", "·": ".", "×": "X",
            "~": "-", "_": "-"}


def _glyph(ch: str):
    ch = _ALIASES.get(ch, ch).upper()
    return _GLYPHS.get(ch, _GLYPHS[" "])


def text_size(text: str, dot: float, gap: float) -> tuple[float, float]:
    pitch = dot + gap
    cols = sum(len(_glyph(c)[0]) + 1 for c in text) - 1 if text else 0
    return max(0, cols * pitch - gap), 7 * pitch - gap


def draw_text(canvas: tk.Canvas, x: float, y: float, text: str, dot: float = 3, gap: float = 1,
              color: str = "#ffffff", anchor: str = "nw", off_color: str | None = None, tag: str = ""):
    """Draw text as dots. anchor: 'nw', 'n', 'center', 'w', 'e', 'ne'."""
    w, h = text_size(text, dot, gap)
    if anchor in ("e", "ne", "se"):
        x -= w
    elif anchor in ("n", "center", "s"):
        x -= w / 2
    if anchor in ("center", "w", "e"):
        y -= h / 2
    elif anchor in ("s", "sw", "se"):
        y -= h
    pitch = dot + gap
    cx = x
    for ch in text:
        g = _glyph(ch)
        for r, row in enumerate(g):
            for c, cell in enumerate(row):
                px, py = cx + c * pitch, y + r * pitch
                if cell == "#":
                    canvas.create_oval(px, py, px + dot, py + dot, fill=color, outline="", tags=tag)
                elif off_color:
                    canvas.create_oval(px, py, px + dot, py + dot, fill=off_color, outline="", tags=tag)
        cx += (len(g[0]) + 1) * pitch
    return w, h


class DotText(tk.Canvas):
    """A label that renders its text in dot-matrix style and sizes itself to fit."""

    def __init__(self, master, text="", dot=3.0, gap=1.0, color="#ffffff", bg="#000000", scale=1.0, **kw):
        super().__init__(master, bg=bg, highlightthickness=0, bd=0, **kw)
        self._dot, self._gap, self._scale = dot, gap, scale
        self._color = color
        self.set(text)

    def set(self, text, color=None):
        if color:
            self._color = color
        self.delete("all")
        d, g = self._dot * self._scale, self._gap * self._scale
        w, h = text_size(text, d, g)
        self.configure(width=max(1, int(w + 2)), height=int(h + 2))
        draw_text(self, 1, 1, text, d, g, self._color)


class DotRing(tk.Canvas):
    """Circular gauge made of dots, with a dot-matrix value in the middle."""

    def __init__(self, master, size=150, dots=44, bg="#000000", on="#ffffff", off="#262626",
                 scale=1.0, **kw):
        s = int(size * scale)
        super().__init__(master, width=s, height=s, bg=bg, highlightthickness=0, bd=0, **kw)
        self.s, self.n, self.scale = s, dots, scale
        self.on, self.off = on, off

    def set(self, pct: float, value: str, caption: str = "", color: str | None = None,
            caption_color: str = "#8c8c8c"):
        self.delete("all")
        s, sc = self.s, self.scale
        r_dot = 3.2 * sc
        radius = s / 2 - r_dot - 2
        lit = round(max(0.0, min(100.0, pct)) / 100 * self.n)
        color = color or self.on
        for i in range(self.n):
            a = -math.pi / 2 + 2 * math.pi * i / self.n
            cx, cy = s / 2 + radius * math.cos(a), s / 2 + radius * math.sin(a)
            self.create_oval(cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot,
                             fill=color if i < lit else self.off, outline="")
        draw_text(self, s / 2, s / 2 - 6 * sc, value, 3.8 * sc, 0.9 * sc, "#ffffff", anchor="center")
        if caption:
            self.create_text(s / 2, s / 2 + 22 * sc, text=caption.upper(), fill=caption_color,
                             font=("Consolas", int(-10 * sc)))


class DotBar(tk.Canvas):
    """Horizontal bar made of small square segments."""

    def __init__(self, master, width=160, height=8, segments=24, bg="#000000", on="#ffffff",
                 off="#262626", scale=1.0, **kw):
        super().__init__(master, width=int(width * scale), height=int(height * scale), bg=bg,
                         highlightthickness=0, bd=0, **kw)
        self.w, self.h = int(width * scale), int(height * scale)
        self.n, self.on, self.off = segments, on, off
        self._frac, self._color = 0.0, on
        self.bind("<Configure>", lambda e: self._draw(e.width))

    def set(self, frac: float, color: str | None = None):
        self._frac = max(0.0, min(1.0, frac))
        self._color = color or self.on
        self._draw(self.winfo_width() if self.winfo_width() > 1 else self.w)

    def _draw(self, width):
        self.delete("all")
        gap = max(2, self.h // 3)
        seg = (width - gap * (self.n - 1)) / self.n
        lit = math.ceil(self._frac * self.n) if self._frac > 0 else 0
        for i in range(self.n):
            x = i * (seg + gap)
            self.create_rectangle(x, 0, x + seg, self.h, outline="",
                                  fill=self._color if i < lit else self.off)
