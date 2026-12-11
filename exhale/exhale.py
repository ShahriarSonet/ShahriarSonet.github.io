"""
Exhale - a monochrome + red, dot-matrix styled app that shows what is slowing
your PC down and, only after you review and confirm, clears what you selected.

Run:  Exhale.exe, or  py exhale.py  (or double-click "Start Exhale.bat")
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import ttk

import customtkinter as ctk

import core
from core import CAUTION, PROTECTED, fmt_bytes, fmt_duration
from dotmatrix import DotBar, DotRing, DotText

# ---------------------------------------------------------------- theme
ctk.set_appearance_mode("dark")

BG = "#000000"
SIDE = "#050505"
CARD = "#0d0d0d"
CARD2 = "#171717"
LINE = "#262626"
EDGE = "#3a3a3a"
TEXT = "#f2f2f2"
WHITE = "#ffffff"
MUTED = "#8c8c8c"
DIM = "#4a4a4a"
RED = "#e8222b"
RED_H = "#c21a22"
BODY = "Segoe UI" if core.IS_WINDOWS else "DejaVu Sans"
MONO = "Consolas" if core.IS_WINDOWS else "DejaVu Sans Mono"
SC = 1.0  # display scaling, set when the window opens

_fonts: dict = {}


def F(size: int, weight: str = "normal", mono: bool = False) -> ctk.CTkFont:
    key = (size, weight, mono)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=MONO if mono else BODY, size=size, weight=weight)
    return _fonts[key]


def resource_path(name: str) -> str:
    """Path to a file shipped with the app (works inside the single .exe too)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def level_color(pct: float, warn=75) -> str:
    """White while fine, red once it's getting high."""
    return RED if pct >= warn else WHITE


def card(master, **kw) -> ctk.CTkFrame:
    kw.setdefault("fg_color", CARD)
    kw.setdefault("corner_radius", 18)
    kw.setdefault("border_width", 1)
    kw.setdefault("border_color", LINE)
    return ctk.CTkFrame(master, **kw)


def label(master, text="", size=13, weight="normal", color=TEXT, mono=False, **kw) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, font=F(size, weight, mono), text_color=color, **kw)


def caps(master, text, color=MUTED, size=11, **kw) -> ctk.CTkLabel:
    """Small all-caps monospace label."""
    return label(master, text.upper(), size, "bold", color, mono=True, **kw)


def dots(master, text, dot=3.0, color=WHITE, bg=CARD, gap=1.0) -> DotText:
    return DotText(master, text.upper(), dot=dot, gap=gap, color=color, bg=bg, scale=SC)


def tag(master, text, color) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=f" {text.upper()} ", font=F(10, "bold", True), text_color=color,
                        fg_color=CARD2, corner_radius=8, height=20)


def _pill(master, text, command, fg, hover, fg_text, height, **kw):
    return ctk.CTkButton(master, text=text, command=command, fg_color=fg, hover_color=hover,
                         text_color=fg_text, font=F(12, "bold", True), corner_radius=height // 2,
                         height=height, **kw)


def white_button(master, text, command, height=42, **kw):
    return _pill(master, text.upper(), command, WHITE, "#d6d6d6", BG, height, **kw)


def red_button(master, text, command, height=42, **kw):
    return _pill(master, text.upper(), command, RED, RED_H, WHITE, height, **kw)


def ghost_button(master, text, command, height=36, **kw):
    return _pill(master, text.upper(), command, "transparent", CARD2, TEXT, height,
                 border_width=1, border_color=EDGE, **kw)


def checkbox(master, var, command):
    return ctk.CTkCheckBox(master, text="", variable=var, width=24, checkbox_width=20, checkbox_height=20,
                           corner_radius=10, border_width=2, fg_color=RED, hover_color=RED_H,
                           border_color=EDGE, checkmark_color=WHITE, command=command)


def switch(master, text, var, command, **kw):
    return ctk.CTkSwitch(master, text=text.upper(), variable=var, command=command, progress_color=RED,
                         fg_color=LINE, button_color=WHITE, button_hover_color="#d6d6d6",
                         font=F(11, "bold", True), text_color=TEXT, **kw)


# ---------------------------------------------------------------- gauge
class Gauge(ctk.CTkFrame):
    """Card with a dotted ring gauge."""

    def __init__(self, master, title):
        super().__init__(master, fg_color=CARD, corner_radius=18, border_width=1, border_color=LINE)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 0))
        caps(head, title).pack(side="left")
        self.led = tk.Canvas(head, width=int(8 * SC), height=int(8 * SC), bg=CARD, highlightthickness=0)
        self.led.pack(side="right")
        self.ring = DotRing(self, size=150, bg=CARD, off=LINE, scale=SC)
        self.ring.pack(pady=(6, 2))
        self.detail = label(self, "", 11, color=MUTED, mono=True, justify="center")
        self.detail.pack(pady=(0, 14), padx=10)
        self.ring.set(0, "--")

    def set(self, pct, value, caption, detail, color):
        self.ring.set(pct, value, caption, color)
        self.detail.configure(text=detail)
        self.led.delete("all")
        s = int(8 * SC)
        self.led.create_oval(0, 0, s, s, fill=RED if color == RED else DIM, outline="")


# ---------------------------------------------------------------- app
class App(ctk.CTk):
    PAGES = (("home", "01  Home"), ("apps", "02  Apps"), ("junk", "03  Junk files"),
             ("memory", "04  Memory"), ("startup", "05  Startup"), ("history", "06  History"))

    PAGE_TEXT = {
        "home": ("Overview", "How your PC is doing right now"),
        "apps": ("Apps", "Running programs, heaviest first. Tick the ones to close."),
        "junk": ("Junk files", "Temporary files and caches that are safe to delete"),
        "memory": ("Memory", "What Windows keeps in spare RAM, and clearing it"),
        "startup": ("Startup", "Programs that launch when you sign in"),
        "history": ("History", "Everything this app has done"),
    }

    def __init__(self):
        super().__init__(fg_color=BG)
        global SC
        SC = ctk.ScalingTracker.get_window_scaling(self)
        self.title(core.APP_NAME + ("  (Administrator)" if core.is_admin() else ""))
        # fit the window to the screen (small laptop screens, 125-150% display scaling)
        sw, sh = self.winfo_screenwidth() / SC, self.winfo_screenheight() / SC
        w, h = int(min(1240, sw - 40)), int(min(820, sh - 90))
        self.geometry(f"{w}x{h}+{max(0, int((sw - w) / 2 * SC))}+{max(0, int((sh - h - 40) / 2 * SC))}")
        self.minsize(min(980, w), min(620, h))
        icon = resource_path("exhale.ico")
        if core.IS_WINDOWS and os.path.exists(icon):
            try:
                self.iconbitmap(icon)
            except tk.TclError:
                pass

        self.groups: list[core.ProcGroup] = []
        self.junk: list[core.JunkTarget] = []
        self.startup: list[core.StartupItem] = []
        self.sel_groups: set[str] = set()
        self.sel_junk: set[str] = set()
        self.force_var = tk.BooleanVar(value=False)
        self.purge_var = tk.BooleanVar(value=False)
        self.show_sys_var = tk.BooleanVar(value=False)
        self.show_small_var = tk.BooleanVar(value=False)
        self.overview: core.Overview | None = None
        self.busy = False
        self.q: queue.Queue = queue.Queue()
        self._app_rows: dict = {}
        self._junk_rows: dict = {}

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_main()
        self.show_page("home")

        self.after(100, self._poll_queue)
        self.after(250, self.scan)
        self.after(3000, self._refresh_stats)
        self.after(600, self._blink)
        core.log.info("App started (admin=%s)", core.is_admin())

    def report_callback_exception(self, exc, val, tb):
        """Any unexpected error is logged and shown instead of failing silently."""
        text = "".join(traceback.format_exception(exc, val, tb))
        core.log.error("UI error: %s", text)
        try:
            self.message("Something went wrong", text[-1200:], RED)
        except Exception:
            pass

    # ------------------------------------------------------------ layout
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=SIDE, corner_radius=0, width=236, border_width=0)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        sb.pack_propagate(False)
        ctk.CTkFrame(self, fg_color=LINE, width=1, corner_radius=0).grid(row=0, column=0, sticky="nse")

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=22, pady=(28, 34))
        row = ctk.CTkFrame(logo, fg_color="transparent")
        row.pack(anchor="w")
        self.rec = tk.Canvas(row, width=int(12 * SC), height=int(12 * SC), bg=SIDE, highlightthickness=0)
        self.rec.pack(side="left", padx=(0, 8))
        dots(row, "EXHALE", 3.6, WHITE, SIDE, gap=0.9).pack(side="left")
        caps(logo, "Give your PC room to breathe", DIM, 10).pack(anchor="w", pady=(6, 0))

        self.nav: dict = {}
        for key, text in self.PAGES:
            b = ctk.CTkButton(sb, text=text.upper(), anchor="w", height=42, corner_radius=21,
                              font=F(12, "bold", True), fg_color="transparent", hover_color=CARD,
                              text_color=MUTED, command=lambda k=key: self.show_page(k))
            b.pack(fill="x", padx=14, pady=2)
            self.nav[key] = b

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=18, pady=20)
        if core.is_admin():
            caps(bottom, "●  Admin mode", RED, 10).pack(anchor="w")
        elif core.IS_WINDOWS:
            caps(bottom, "Some extras need admin", DIM, 10).pack(anchor="w")
            ghost_button(bottom, "Restart as admin", self.restart_admin).pack(fill="x", pady=(8, 0))

    def _blink(self):
        """The little red 'recording' dot next to the logo pulses while working."""
        s = int(12 * SC)
        self.rec.delete("all")
        on = not self.busy or int(time.time() * 2) % 2 == 0
        self.rec.create_oval(1, 1, s - 1, s - 1, fill=RED if on else SIDE, outline="")
        self.after(500, self._blink)

    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(main, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=30, pady=(26, 14))
        top.grid_columnconfigure(0, weight=1)
        self.page_title = dots(top, "", 4.6, WHITE, BG, gap=1.1)
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_sub = caps(top, "", MUTED, 11, height=18)
        self.page_sub.grid(row=1, column=0, sticky="w", pady=(10, 0))
        right = ctk.CTkFrame(top, fg_color="transparent")
        right.grid(row=0, column=1, rowspan=2, sticky="e")
        self.status_lbl = caps(right, "", MUTED, 10)
        self.status_lbl.pack(side="left", padx=12)
        self.spinner = ctk.CTkProgressBar(right, width=90, height=4, mode="indeterminate",
                                          progress_color=RED, fg_color=LINE)
        self.scan_btn = ghost_button(right, "↻  Rescan", self.scan, width=120)
        self.scan_btn.pack(side="left")

        self.container = ctk.CTkFrame(main, fg_color="transparent")
        self.container.grid(row=1, column=0, sticky="nsew", padx=30)
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        bar = card(main, corner_radius=30)
        bar.grid(row=2, column=0, sticky="ew", padx=30, pady=(12, 22))
        bar.grid_columnconfigure(1, weight=1)
        self.sel_dot = tk.Canvas(bar, width=int(10 * SC), height=int(10 * SC), bg=CARD, highlightthickness=0)
        self.sel_dot.grid(row=0, column=0, padx=(22, 0))
        self.summary_lbl = caps(bar, "Nothing selected", MUTED, 11, anchor="w")
        self.summary_lbl.grid(row=0, column=1, sticky="w", padx=12, pady=14)
        self.clear_btn = ghost_button(bar, "Clear", self.clear_selection, width=90)
        self.clear_btn.grid(row=0, column=2, padx=6)
        self.clean_btn = white_button(bar, "Review & clean  →", self.review, width=200)
        self.clean_btn.grid(row=0, column=3, padx=(6, 10), pady=10)

        self.pages = {
            "home": self._build_home(),
            "apps": self._build_apps(),
            "junk": self._build_junk(),
            "memory": self._build_memory(),
            "startup": self._build_startup(),
            "history": self._build_history(),
        }

    def show_page(self, key):
        for frame in self.pages.values():
            frame.grid_forget()
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        for k, b in self.nav.items():
            active = k == key
            b.configure(fg_color=CARD2 if active else "transparent", text_color=WHITE if active else MUTED)
        title, sub = self.PAGE_TEXT[key]
        self.page_title.set(title.upper())
        self.page_sub.configure(text=sub.upper())
        if key == "history":
            self._load_log()

    # ------------------------------------------------------------- pages
    def _scroll(self):
        return ctk.CTkScrollableFrame(self.container, fg_color="transparent", scrollbar_button_color=LINE,
                                      scrollbar_button_hover_color=EDGE)

    def _build_home(self):
        page = self._scroll()
        page.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="g")
        self.g_ram = Gauge(page, "Memory")
        self.g_cpu = Gauge(page, "CPU")
        self.g_disk = Gauge(page, "Disk " + core.system_drive().rstrip("\\"))
        self.g_swap = Gauge(page, "Page file")
        for i, g in enumerate((self.g_ram, self.g_cpu, self.g_disk, self.g_swap)):
            g.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6), pady=(2, 12))

        hero = card(page)
        hero.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 12))
        hero.grid_columnconfigure(0, weight=1)
        self.verdict_box = ctk.CTkFrame(hero, fg_color="transparent")
        self.verdict_box.grid(row=0, column=0, sticky="nsew", padx=24, pady=22)
        caps(self.verdict_box, "Scanning your PC…").pack(anchor="w")
        btns = ctk.CTkFrame(hero, fg_color="transparent")
        btns.grid(row=0, column=1, padx=24, pady=22, sticky="e")
        self.boost_btn = red_button(btns, "⚡  Quick boost", self.quick_boost, height=56, width=220)
        self.boost_btn.configure(font=F(14, "bold", True))
        self.boost_btn.pack()
        caps(btns, "You review before it runs", DIM, 10).pack(pady=(8, 0))

        drives = card(page)
        drives.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(0, 12))
        dh = ctk.CTkFrame(drives, fg_color="transparent")
        dh.pack(fill="x", padx=24, pady=(18, 8))
        caps(dh, "Drives", TEXT, 12).pack(side="left")
        self.drives_count = caps(dh, "", DIM, 10)
        self.drives_count.pack(side="right")
        self.drives_box = ctk.CTkFrame(drives, fg_color="transparent")
        self.drives_box.pack(fill="x", padx=24, pady=(0, 20))
        self.drives_box.grid_columnconfigure(2, weight=1)

        heavy = card(page)
        heavy.grid(row=3, column=0, columnspan=4, sticky="ew")
        head = ctk.CTkFrame(heavy, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(18, 8))
        caps(head, "Using the most memory", TEXT, 12).pack(side="left")
        ctk.CTkButton(head, text="ALL APPS →", command=lambda: self.show_page("apps"), width=100,
                      fg_color="transparent", hover_color=CARD2, text_color=RED, font=F(11, "bold", True),
                      corner_radius=14, height=28).pack(side="right")
        self.heavy_box = ctk.CTkFrame(heavy, fg_color="transparent")
        self.heavy_box.pack(fill="x", padx=24, pady=(0, 20))
        self.heavy_box.grid_columnconfigure(1, weight=1)
        return page

    def _build_apps(self):
        page = ctk.CTkFrame(self.container, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)
        opts = card(page, corner_radius=26)
        opts.grid(row=0, column=0, sticky="ew", pady=(2, 10))
        switch(opts, "Force-close after 8 s (unsaved work is lost)", self.force_var,
               self._update_summary).pack(side="left", padx=20, pady=12)
        switch(opts, "Windows processes", self.show_sys_var, self._fill_apps).pack(side="right", padx=(4, 20))
        switch(opts, "Small apps", self.show_small_var, self._fill_apps).pack(side="right", padx=4)

        header = ctk.CTkFrame(page, fg_color="transparent", height=20)
        header.grid(row=1, column=0, sticky="ew", padx=(0, 22))
        self._app_cols(header)
        for col, text, sticky in ((1, "App", "w"), (2, "Memory", "w"), (3, "CPU", "e"), (4, "Running", "e"),
                                  (5, "Status", "w")):
            caps(header, text, DIM, 10, height=18).grid(row=0, column=col, sticky=sticky, padx=6)
        self.apps_list = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=LINE,
                                                scrollbar_button_hover_color=EDGE)
        self.apps_list.grid(row=2, column=0, sticky="nsew")
        self.apps_list.grid_columnconfigure(0, weight=1)
        return page

    @staticmethod
    def _app_cols(frame):
        for col, w, weight in ((0, 50, 0), (1, 260, 1), (2, 180, 0), (3, 70, 0), (4, 100, 0), (5, 120, 0)):
            frame.grid_columnconfigure(col, minsize=w, weight=weight)

    def _build_junk(self):
        page = self._scroll()
        page.grid_columnconfigure(0, weight=1)
        self.junk_list = page
        return page

    def _build_memory(self):
        page = self._scroll()
        page.grid_columnconfigure((0, 1), weight=1, uniform="m")
        self.mem_standby = self._stat_tile(page, "Standby cache", 0)
        self.mem_free = self._stat_tile(page, "Completely empty RAM", 1)
        info = card(page)
        info.grid(row=1, column=0, columnspan=2, sticky="ew", pady=12)
        caps(info, "How Windows uses RAM", TEXT, 12).pack(anchor="w", padx=24, pady=(20, 8))
        for t in (
            "Windows keeps recently used files in spare RAM (the “standby” cache) so apps open faster. "
            "It's handed back instantly when an app needs it, so it doesn't slow your PC down.",
            "Closing a heavy app (Apps page) is what really frees memory.",
            "Clearing the cache makes free RAM jump up and can help some games that stutter after long "
            "sessions. Apps may open a little slower for a while as the cache refills.",
        ):
            r = ctk.CTkFrame(info, fg_color="transparent")
            r.pack(fill="x", padx=24, pady=3)
            label(r, "●", 8, color=RED, width=14).pack(side="left", anchor="n", pady=(4, 0))
            label(r, t, 13, color=MUTED, wraplength=820, justify="left").pack(side="left", padx=8)
        self.purge_switch = switch(info, "Clear the standby memory cache when I clean", self.purge_var,
                                   self._update_summary)
        self.purge_switch.pack(anchor="w", padx=24, pady=(18, 4))
        self.purge_note = caps(info, "", RED, 10)
        self.purge_note.pack(anchor="w", padx=24, pady=(0, 20))
        return page

    def _stat_tile(self, parent, title, col):
        t = card(parent)
        t.grid(row=0, column=col, sticky="ew", padx=(0, 6) if col == 0 else (6, 0), pady=(2, 0))
        caps(t, title).pack(anchor="w", padx=24, pady=(18, 10))
        v = dots(t, "--", 4.6, WHITE, CARD, gap=1.1)
        v.pack(anchor="w", padx=24, pady=(0, 20))
        return v

    def _build_startup(self):
        page = ctk.CTkFrame(self.container, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        note = card(page)
        note.grid(row=0, column=0, sticky="ew", pady=(2, 10))
        label(note, "Fewer startup apps means a faster boot and more free RAM. Flip a switch to turn one off. "
                    "It's the same setting Task Manager uses, so you can turn it back on any time. "
                    "Changes apply next time you sign in.", 13, color=MUTED, wraplength=860,
              justify="left").pack(anchor="w", padx=22, pady=14)
        self.startup_list = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=LINE,
                                                   scrollbar_button_hover_color=EDGE)
        self.startup_list.grid(row=1, column=0, sticky="nsew")
        self.startup_list.grid_columnconfigure(0, weight=1)
        return page

    def _build_history(self):
        page = card(self.container)
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        self.log_text = ctk.CTkTextbox(page, font=F(12, mono=True), fg_color=CARD, text_color=MUTED,
                                       wrap="none", scrollbar_button_color=LINE)
        self.log_text.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 16))
        label(row, core.LOG_PATH, 10, color=DIM, mono=True).pack(side="left")
        if core.IS_WINDOWS:
            ghost_button(row, "Open folder", lambda: os.startfile(core.app_data_dir()), width=120).pack(side="right")
        ghost_button(row, "Refresh", self._load_log, width=100).pack(side="right", padx=6)
        return page

    # ------------------------------------------------- background work
    def run_bg(self, fn, done):
        def worker():
            try:
                self.q.put(("done", done, fn()))
            except Exception:
                self.q.put(("error", None, traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self):
        try:
            while True:
                kind, cb, payload = self.q.get_nowait()
                if kind == "done":
                    cb(payload)
                elif kind == "progress":
                    self.status_lbl.configure(text=payload.upper())
                elif kind == "error":
                    core.log.error("Error: %s", payload)
                    self._set_busy(False)
                    self.message("Something went wrong", payload[-1200:], RED)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _set_busy(self, busy, text=""):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.boost_btn, self.clean_btn, self.clear_btn):
            b.configure(state=state)
        self.status_lbl.configure(text=text.upper())
        if busy:
            self.spinner.pack(side="left", padx=(0, 12), before=self.scan_btn)
            self.spinner.start()
        else:
            self.spinner.stop()
            self.spinner.pack_forget()

    # ----------------------------------------------------------- scan
    def scan(self, then=None):
        if self.busy:
            return
        self._set_busy(True, "Scanning…")

        def work():
            self.q.put(("progress", None, "Checking memory and CPU…"))
            ov = core.get_overview(0.5)
            self.q.put(("progress", None, "Looking at running apps…"))
            groups = core.scan_processes()
            self.q.put(("progress", None, "Measuring junk files…"))
            junk = [core.scan_junk_target(t) for t in core.build_junk_targets()]
            startup = core.list_startup_items() if core.IS_WINDOWS else []
            return ov, groups, junk, startup

        def done(res):
            self.overview, self.groups, self.junk, self.startup = res
            self.sel_groups &= {g.key for g in self.groups if g.category != PROTECTED}
            self.sel_junk &= {t.key for t in self.junk if not t.unavailable and t.size}
            self._show_overview(self.overview)
            self._fill_drives()
            self._fill_heavy()
            self._fill_apps()
            self._fill_junk()
            self._fill_memory()
            self._fill_startup()
            self._set_busy(False, "Updated " + time.strftime("%H:%M"))
            self._update_summary()
            if then:
                then()

        self.run_bg(work, done)

    def _refresh_stats(self):
        if not self.busy:
            try:
                self._show_overview(core.get_overview(cpu_interval=None), verdicts=False)
            except Exception:
                pass
        self.after(3000, self._refresh_stats)

    def _show_overview(self, ov: core.Overview, verdicts=True):
        used = ov.ram_total - ov.ram_available
        self.g_ram.set(ov.ram_used_pct, f"{ov.ram_used_pct:.0f}%", "used",
                       f"{fmt_bytes(used)} / {fmt_bytes(ov.ram_total)}\n{fmt_bytes(ov.ram_available)} available",
                       level_color(ov.ram_used_pct))
        self.g_cpu.set(ov.cpu_pct, f"{ov.cpu_pct:.0f}%", "busy", f"{os.cpu_count()} logical cores\n ",
                       level_color(ov.cpu_pct, 60))
        self.g_disk.set(ov.disk_used_pct, f"{ov.disk_used_pct:.0f}%", "full",
                        f"{fmt_bytes(ov.disk_free)} free\nof {fmt_bytes(ov.disk_total)}",
                        level_color(ov.disk_used_pct, 85))
        if ov.swap_total:
            self.g_swap.set(ov.swap_pct, f"{ov.swap_pct:.0f}%", "used",
                            f"{fmt_bytes(ov.swap_used)} / {fmt_bytes(ov.swap_total)}\ndisk used as RAM",
                            level_color(ov.swap_pct, 70))
        else:
            self.g_swap.set(0, "OFF", "", "No page file\n ", WHITE)
        if not verdicts:
            return
        for w in self.verdict_box.winfo_children():
            w.destroy()
        levels = [lv for lv, _ in ov.verdicts]
        worst = "bad" if "bad" in levels else "warn" if "warn" in levels else "ok"
        text, color = {"ok": ("PC looks healthy", WHITE), "warn": ("PC is a bit busy", RED),
                       "bad": ("PC under pressure", RED)}[worst]
        dots(self.verdict_box, text, 3.2, color, CARD, gap=0.9).pack(anchor="w", pady=(0, 12))
        for level, msg in ov.verdicts:
            row = ctk.CTkFrame(self.verdict_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            label(row, "○" if level == "ok" else "●", 9, color=MUTED if level == "ok" else RED,
                  width=14).pack(side="left", anchor="n", pady=(4, 0))
            label(row, msg, 13, color=MUTED, wraplength=520, justify="left", anchor="w").pack(side="left", padx=8)

    # ------------------------------------------------------- home list
    def _fill_drives(self):
        for w in self.drives_box.winfo_children():
            w.destroy()
        drives = self.overview.drives if self.overview else []
        self.drives_count.configure(text=f"{len(drives)} found")
        for i, d in enumerate(drives):
            dots(self.drives_box, d.letter if core.IS_WINDOWS else "/", 3.0, WHITE, CARD, gap=0.8).grid(
                row=i, column=0, sticky="w", pady=8)
            name = d.label or ("Local disk" if d.kind == "fixed" else "USB drive")
            info = ctk.CTkFrame(self.drives_box, fg_color="transparent")
            info.grid(row=i, column=1, sticky="w", padx=(16, 10))
            label(info, name if core.IS_WINDOWS else d.letter, 13, "bold", anchor="w", height=18,
                  width=170).pack(anchor="w")
            kind = "Windows drive" if d.is_system else ("USB / removable" if d.kind == "removable" else "Drive")
            caps(info, kind, RED if d.is_system else DIM, 9, height=14).pack(anchor="w")
            bar = DotBar(self.drives_box, width=360, height=8, segments=40, bg=CARD, off=LINE, scale=SC)
            bar.grid(row=i, column=2, sticky="ew", padx=10)
            bar.set(d.used_pct / 100, RED if d.used_pct >= 90 else WHITE)
            label(self.drives_box, f"{fmt_bytes(d.free)} free / {fmt_bytes(d.total)}", 11, "bold",
                  RED if d.used_pct >= 90 else TEXT, mono=True, anchor="e", width=190).grid(row=i, column=3, sticky="e")

    def _fill_heavy(self):
        for w in self.heavy_box.winfo_children():
            w.destroy()
        top = [g for g in self.groups if g.category != PROTECTED and g.memory > 0][:5]
        if not top:
            caps(self.heavy_box, "Nothing heavy running").grid(row=0, column=0, sticky="w")
            return
        biggest = max(g.memory for g in top) or 1
        for i, g in enumerate(top):
            label(self.heavy_box, g.display, 13, anchor="w", width=220).grid(row=i, column=0, sticky="w", pady=5)
            bar = DotBar(self.heavy_box, width=400, height=8, segments=40, bg=CARD, off=LINE, scale=SC)
            bar.grid(row=i, column=1, sticky="ew", padx=16)
            bar.set(g.memory / biggest, RED if g.memory > 2 * core.GB else WHITE)
            label(self.heavy_box, fmt_bytes(g.memory), 12, "bold", mono=True, anchor="e", width=90).grid(
                row=i, column=2)

    # ------------------------------------------------------------ apps
    def _fill_apps(self):
        for w in self.apps_list.winfo_children():
            w.destroy()
        self._app_rows.clear()
        now = time.time()
        shown = hidden = 0
        biggest = max((g.memory for g in self.groups if g.category != PROTECTED), default=1) or 1
        for g in self.groups:
            if g.category == PROTECTED and not self.show_sys_var.get():
                hidden += 1
                continue
            small = g.memory < 30 * core.MB and g.cpu < 1
            if small and not self.show_small_var.get() and g.key not in self.sel_groups:
                hidden += 1
                continue
            self._app_row(g, shown, now, biggest)
            shown += 1
        if hidden:
            caps(self.apps_list, f"{hidden} small or Windows processes hidden. Use the switches above.",
                 DIM, 10).grid(row=shown, column=0, pady=14)

    def _app_row(self, g: core.ProcGroup, i, now, biggest):
        prot = g.category == PROTECTED
        checked = g.key in self.sel_groups
        row = card(self.apps_list, corner_radius=16, border_color=RED if checked else LINE)
        row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 8))
        self._app_cols(row)
        var = tk.BooleanVar(value=checked)
        if prot:
            label(row, "○", 12, color=DIM).grid(row=0, column=0, rowspan=2, padx=(16, 0))
        else:
            checkbox(row, var, lambda k=g.key, v=var: self._set_app(k, v.get())).grid(
                row=0, column=0, rowspan=2, padx=(18, 0), pady=12)
            self._app_rows[g.key] = row
        name_color = DIM if prot else TEXT
        title = g.display + (f"   ×{g.count}" if g.count > 1 else "")
        label(row, title, 14, "bold", name_color, anchor="w", height=20).grid(
            row=0, column=1, sticky="sw", padx=6, pady=(12, 0))
        label(row, g.reason[0].upper() + g.reason[1:], 11, color=RED if g.category == CAUTION else DIM,
              anchor="w", height=16).grid(row=1, column=1, sticky="nw", padx=6, pady=(0, 12))
        memf = ctk.CTkFrame(row, fg_color="transparent")
        memf.grid(row=0, column=2, rowspan=2, sticky="w", padx=6)
        label(memf, fmt_bytes(g.memory), 12, "bold", name_color, mono=True, anchor="w", height=18).pack(anchor="w")
        bar = DotBar(memf, width=150, height=6, segments=20, bg=CARD, off=LINE, scale=SC)
        bar.pack(anchor="w", pady=(4, 0))
        bar.set(g.memory / biggest, DIM if prot else (RED if g.memory > 2 * core.GB else WHITE))
        label(row, f"{g.cpu:.1f}%", 12, color=RED if g.cpu >= 20 else name_color, mono=True).grid(
            row=0, column=3, rowspan=2, sticky="e", padx=6)
        label(row, fmt_duration(now - g.oldest_start), 11, color=MUTED, mono=True).grid(
            row=0, column=4, rowspan=2, sticky="e", padx=6)
        tc = {PROTECTED: DIM, CAUTION: RED}.get(g.category, TEXT)
        tt = {PROTECTED: "Protected", CAUTION: "Careful"}.get(g.category, "Safe")
        tag(row, tt, tc).grid(row=0, column=5, rowspan=2, sticky="w", padx=6)
        if not prot:  # click anywhere on the row to tick it
            def toggle(_e, k=g.key, v=var):
                v.set(not v.get())
                self._set_app(k, v.get())
            for w in [row] + list(row.winfo_children()) + list(memf.winfo_children()):
                if not isinstance(w, ctk.CTkCheckBox):
                    w.bind("<Button-1>", toggle)

    def _set_app(self, key, on):
        (self.sel_groups.add if on else self.sel_groups.discard)(key)
        row = self._app_rows.get(key)
        if row:
            row.configure(border_color=RED if on else LINE)
        self._update_summary()

    # ------------------------------------------------------------ junk
    def _fill_junk(self):
        for w in self.junk_list.winfo_children():
            w.destroy()
        self._junk_rows.clear()
        for i, t in enumerate(self.junk):
            usable = not t.unavailable and t.size > 0
            checked = t.key in self.sel_junk
            row = card(self.junk_list, corner_radius=16, border_color=RED if checked else LINE)
            row.grid(row=i, column=0, sticky="ew", pady=4, padx=(0, 8))
            row.grid_columnconfigure(1, weight=1)
            var = tk.BooleanVar(value=checked)
            if usable:
                checkbox(row, var, lambda k=t.key, v=var: self._set_junk(k, v.get())).grid(
                    row=0, column=0, rowspan=2, padx=(18, 4))
                self._junk_rows[t.key] = row
            else:
                label(row, "○", 12, color=DIM, width=24).grid(row=0, column=0, rowspan=2, padx=(18, 4))
            label(row, t.title, 15, "bold", TEXT if usable else DIM, anchor="w").grid(
                row=0, column=1, sticky="w", padx=8, pady=(14, 0))
            note = t.description
            if t.unavailable:
                note = t.unavailable[0].upper() + t.unavailable[1:] + ". " + note
            elif t.skipped_recent:
                note += f" ({t.skipped_recent} recent file(s) will be kept.)"
            label(row, note, 12, color=RED if t.unavailable else MUTED, anchor="w", justify="left",
                  wraplength=540).grid(row=1, column=1, sticky="w", padx=8, pady=(0, 14))
            sizef = ctk.CTkFrame(row, fg_color="transparent")
            sizef.grid(row=0, column=2, rowspan=2, padx=12)
            dots(sizef, fmt_bytes(t.size) if t.size else "EMPTY", 3.0, WHITE if usable else DIM, CARD, gap=0.8).pack(
                anchor="e")
            if t.special != "recyclebin":
                caps(sizef, f"{len(t.files)} files", MUTED, 10, height=16).pack(anchor="e", pady=(4, 0))
            if t.files and t.special != "recyclebin":
                ghost_button(row, "View", lambda tt=t: self.view_files(tt), width=80).grid(
                    row=0, column=3, rowspan=2, padx=(4, 18))
            else:
                ctk.CTkFrame(row, fg_color="transparent", width=80, height=1).grid(
                    row=0, column=3, rowspan=2, padx=(4, 18))

    def _set_junk(self, key, on):
        (self.sel_junk.add if on else self.sel_junk.discard)(key)
        row = self._junk_rows.get(key)
        if row:
            row.configure(border_color=RED if on else LINE)
        self._update_summary()

    def view_files(self, t: core.JunkTarget):
        win = self._dialog(f"Files in {t.title}", 940, 600)
        shown = t.files[:2000]
        head = f"{len(t.files)} files  /  {fmt_bytes(t.size)}  /  biggest first"
        if len(t.files) > len(shown):
            head += f"  /  showing first {len(shown)}"
        dots(win, t.title, 3.4, WHITE, BG, gap=1.2).pack(anchor="w", padx=26, pady=(24, 0))
        caps(win, head).pack(anchor="w", padx=26, pady=(10, 0))
        frame = card(win)
        frame.pack(fill="both", expand=True, padx=26, pady=14)
        st = ttk.Style(win)
        st.theme_use("clam")
        st.configure("Dot.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, borderwidth=0,
                     rowheight=int(26 * SC), font=(MONO, 10))
        st.configure("Dot.Treeview.Heading", background=CARD, foreground=MUTED, borderwidth=0, relief="flat",
                     font=(MONO, 9, "bold"))
        st.map("Dot.Treeview", background=[("selected", CARD2)], foreground=[("selected", WHITE)])
        st.map("Dot.Treeview.Heading", background=[("active", CARD2)])
        tv = ttk.Treeview(frame, columns=("size", "path"), show="headings", style="Dot.Treeview")
        tv.heading("size", text="SIZE")
        tv.heading("path", text="FILE")
        tv.column("size", width=int(90 * SC), anchor="e", stretch=False)
        tv.column("path", width=int(740 * SC), anchor="w")
        sb = ctk.CTkScrollbar(frame, command=tv.yview, button_color=LINE, button_hover_color=EDGE)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=14)
        sb.pack(side="right", fill="y", padx=6, pady=14)
        for path, size in shown:
            tv.insert("", "end", values=(fmt_bytes(size), path))
        ghost_button(win, "Close", win.destroy, width=110).pack(pady=(0, 20))

    # ---------------------------------------------------------- memory
    def _fill_memory(self):
        ov = self.overview
        if ov is None:
            return
        if ov.standby is not None:
            self.mem_standby.set(fmt_bytes(ov.standby), WHITE)
        else:
            self.mem_standby.set("ADMIN ONLY" if core.IS_WINDOWS else "N/A", DIM)
        self.mem_free.set(fmt_bytes(ov.ram_free), WHITE)
        can = core.IS_WINDOWS and core.is_admin()
        self.purge_switch.configure(state="normal" if can else "disabled")
        if not can:
            self.purge_var.set(False)
            self.purge_note.configure(text="NEEDS ADMIN RIGHTS. USE “RESTART AS ADMIN” IN THE SIDEBAR."
                                      if core.IS_WINDOWS else "ONLY AVAILABLE ON WINDOWS.")
        else:
            self.purge_note.configure(text="")

    # --------------------------------------------------------- startup
    def _fill_startup(self):
        for w in self.startup_list.winfo_children():
            w.destroy()
        if not core.IS_WINDOWS:
            caps(self.startup_list, "Startup apps can only be managed on Windows").grid(row=0, column=0, pady=20)
            return
        if not self.startup:
            caps(self.startup_list, "No startup apps found").grid(row=0, column=0, pady=20)
            return
        for i, s in enumerate(self.startup):
            row = card(self.startup_list, corner_radius=16)
            row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 8))
            row.grid_columnconfigure(0, weight=1)
            label(row, s.name, 14, "bold", anchor="w", height=20).grid(row=0, column=0, sticky="w",
                                                                        padx=22, pady=(12, 0))
            cmd = s.command if len(s.command) < 110 else s.command[:107] + "…"
            label(row, cmd, 10, color=DIM, mono=True, anchor="w", height=16).grid(
                row=1, column=0, sticky="w", padx=22, pady=(0, 12))
            caps(row, s.source + ("  /  admin" if s.needs_admin else ""), MUTED, 10).grid(
                row=0, column=1, rowspan=2, padx=12)
            var = tk.BooleanVar(value=s.enabled)
            state = caps(row, "On" if s.enabled else "Off", WHITE if s.enabled else DIM, 11, width=34)
            state.grid(row=0, column=2, rowspan=2)
            ctk.CTkSwitch(row, text="", variable=var, width=50, progress_color=RED, fg_color=LINE,
                          button_color=WHITE, button_hover_color="#d6d6d6",
                          command=lambda it=s, v=var, lb=state: self._toggle_startup(it, v, lb)).grid(
                row=0, column=3, rowspan=2, padx=(4, 18))

    def _toggle_startup(self, item, var, lbl):
        ok, msg = core.set_startup_enabled(item, var.get())
        if not ok:
            var.set(item.enabled)
            self.message("Couldn't change that startup app", f"{item.name}: {msg}", RED)
        lbl.configure(text="ON" if item.enabled else "OFF", text_color=WHITE if item.enabled else DIM)

    def _load_log(self):
        try:
            with open(core.LOG_PATH, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-500:]
        except OSError:
            lines = []
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", "".join(lines) or "Nothing yet.")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # --------------------------------------------------------- summary
    def _selection(self):
        groups = [g for g in self.groups if g.key in self.sel_groups]
        junk = [t for t in self.junk if t.key in self.sel_junk]
        return groups, junk, bool(self.purge_var.get())

    def _update_summary(self):
        groups, junk, purge = self._selection()
        parts = []
        if groups:
            n = len(groups)
            parts.append(f"{n} app{'s' if n > 1 else ''} ~{fmt_bytes(sum(g.memory for g in groups))}")
        if junk:
            parts.append(f"{fmt_bytes(sum(t.size for t in junk))} junk")
        if purge:
            parts.append("memory cache")
        s = int(10 * SC)
        self.sel_dot.delete("all")
        self.sel_dot.create_oval(0, 0, s, s, fill=RED if parts else DIM, outline="")
        if parts:
            self.summary_lbl.configure(text=("Selected   " + "   /   ".join(parts)).upper(), text_color=TEXT)
        else:
            self.summary_lbl.configure(text="NOTHING SELECTED. TICK ITEMS ON ANY PAGE, OR TRY QUICK BOOST.",
                                       text_color=MUTED)

    def clear_selection(self):
        self.sel_groups.clear()
        self.sel_junk.clear()
        self.purge_var.set(False)
        self._fill_apps()
        self._fill_junk()
        self._update_summary()

    # ---------------------------------------------------------- dialogs
    def _dialog(self, title, w, h) -> ctk.CTkToplevel:
        win = ctk.CTkToplevel(self, fg_color=BG)
        win.title(title)
        win.geometry(f"{w}x{h}")
        win.transient(self)

        def focus():
            try:
                win.lift()
                win.focus_force()
                win.grab_set()
            except tk.TclError:
                pass
        win.after(150, focus)
        return win

    def message(self, title, text, color=WHITE):
        win = self._dialog(title, 540, 300)
        caps(win, title, color, 13).pack(anchor="w", padx=26, pady=(26, 10))
        label(win, text, 13, color=MUTED, wraplength=480, justify="left").pack(anchor="w", padx=26)
        white_button(win, "OK", win.destroy, width=110, height=40).pack(side="bottom", pady=22)

    def restart_admin(self):
        if core.relaunch_as_admin():
            self.destroy()

    def quick_boost(self):
        if self.busy:
            return

        def pick():
            self.sel_groups.clear()
            self.sel_junk = {t.key for t in self.junk if t.quick_boost and not t.unavailable and t.size > 0}
            self.purge_var.set(core.IS_WINDOWS and core.is_admin())
            self._fill_apps()
            self._fill_junk()
            self._update_summary()
            self.review(quick=True)

        self.scan(then=pick)

    def review(self, quick=False):
        groups, junk, purge = self._selection()
        if not (groups or junk or purge):
            if quick:
                self.message("Nothing to clear automatically",
                             "Quick Boost found no junk worth clearing. The biggest win now is closing a heavy "
                             "app on the Apps page.")
            else:
                self.message("Nothing selected", "Tick apps on the Apps page or locations on the Junk files "
                                                 "page, or click Quick Boost.")
            return
        win = self._dialog("Review before cleaning", 780, 700)
        dots(win, "REVIEW", 4.6, WHITE, BG, gap=1.1).pack(anchor="w", padx=28, pady=(26, 0))
        caps(win, "Nothing has changed yet. This is exactly what will happen.").pack(anchor="w", padx=28,
                                                                                     pady=(10, 0))

        foot = card(win, corner_radius=30)
        foot.pack(side="bottom", fill="x", padx=26, pady=(0, 22))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent", scrollbar_button_color=LINE)
        body.pack(fill="both", expand=True, padx=22, pady=14)
        counter = [0]

        def section(title):
            counter[0] += 1
            h = ctk.CTkFrame(body, fg_color="transparent")
            h.pack(anchor="w", pady=(12, 6), padx=4)
            caps(h, f"{counter[0]:02d}", RED, 11).pack(side="left")
            caps(h, title, TEXT, 11).pack(side="left", padx=10)
            box = card(body, corner_radius=16)
            box.pack(fill="x", padx=4)
            return box

        def item(box, left, right="", note="", note_color=MUTED):
            r = ctk.CTkFrame(box, fg_color="transparent")
            r.pack(fill="x", padx=18, pady=(10, 0 if note else 10))
            label(r, left, 13, anchor="w").pack(side="left")
            if right:
                label(r, right, 12, "bold", mono=True, anchor="e").pack(side="right")
            if note:
                label(box, note, 11, color=note_color, mono=note_color == DIM, anchor="w", justify="left",
                      wraplength=640).pack(anchor="w", padx=18, pady=(0, 10))

        def hint(text, color=MUTED):
            label(body, text, 12, color=color, wraplength=680, justify="left").pack(anchor="w", padx=8, pady=(8, 0))

        ram_est = disk_est = 0
        if groups:
            n = len(groups)
            box = section(f"Close {n} app{'s' if n > 1 else ''}")
            for g in groups:
                ram_est += g.memory
                warn = (f"● {g.reason[0].upper() + g.reason[1:]}. Save your work first."
                        if g.category == CAUTION else "")
                item(box, g.display + (f"  ({g.count} processes)" if g.count > 1 else ""),
                     "~" + fmt_bytes(g.memory), warn, RED)
            if self.force_var.get():
                hint("Apps that don't close within 8 seconds will be FORCE-closed (unsaved work lost).", RED)
            else:
                hint("Apps are asked to close normally. If one asks “Save changes?”, answer it.")
        if junk:
            box = section("Delete junk files")
            for t in junk:
                disk_est += t.size
                ex = ""
                if t.special != "recyclebin" and t.files:
                    ex = "e.g. " + "\n     ".join(p for p, _ in t.files[:2])
                item(box, t.title + ("" if t.special == "recyclebin" else f"  ({len(t.files)} files)"),
                     fmt_bytes(t.size), ex, DIM)
            hint("Files in use are skipped automatically.")
        if purge:
            box = section("Clear memory cache")
            sbs = self.overview.standby if self.overview else None
            item(box, "Windows standby cache", "~" + fmt_bytes(sbs) if sbs else "",
                 "Raises free RAM. Apps may reopen a little slower for a while.")
        if quick and not groups:
            heavy = [g for g in self.groups if g.category != PROTECTED][:3]
            if heavy:
                box = section("Tip: biggest memory users (not selected)")
                for g in heavy:
                    item(box, g.display, fmt_bytes(g.memory))
                hint("Closing one of these frees far more RAM. Tick them on the Apps page.")

        txt = f"Expected  ~{fmt_bytes(ram_est)} RAM  /  {fmt_bytes(disk_est)} disk"
        if purge:
            txt += "  /  + cache"
        caps(foot, txt, WHITE, 12).pack(side="left", padx=24, pady=16)

        def go():
            win.destroy()
            self.clean(groups, junk, purge)

        red_button(foot, "Clean now", go, width=140).pack(side="right", padx=(6, 10), pady=10)
        ghost_button(foot, "Cancel", win.destroy, width=100).pack(side="right")

    # ------------------------------------------------------------ clean
    def clean(self, groups, junk, purge):
        force = bool(self.force_var.get())
        self._set_busy(True, "Cleaning…")
        core.log.info("=== Clean started: %d app(s), %d junk location(s), purge=%s, force=%s ===",
                      len(groups), len(junk), purge, force)

        def work():
            before = core.get_overview(0.3)
            results = {"programs": [], "junk": [], "purge": None}
            for g in groups:
                self.q.put(("progress", None, f"Closing {g.display}…"))
                results["programs"].append(core.close_group(g, force))
            for t in junk:
                self.q.put(("progress", None, f"Deleting {t.title}…"))
                results["junk"].append(core.delete_junk_target(t))
            if purge:
                self.q.put(("progress", None, "Clearing memory cache…"))
                results["purge"] = core.purge_standby_list()
                core.log.info("Standby purge: %s", results["purge"])
            self.q.put(("progress", None, "Measuring the result…"))
            time.sleep(2)
            after = core.get_overview(0.3)
            core.log.info("=== Clean finished: available RAM %s -> %s, disk free %s -> %s ===",
                          fmt_bytes(before.ram_available), fmt_bytes(after.ram_available),
                          fmt_bytes(before.disk_free), fmt_bytes(after.disk_free))
            return before, after, results

        def done(res):
            self._set_busy(False)
            self.sel_groups.clear()
            self.sel_junk.clear()
            self.purge_var.set(False)
            self.show_results(*res)
            self.scan()

        self.run_bg(work, done)

    def show_results(self, before: core.Overview, after: core.Overview, results):
        win = self._dialog("Done", 760, 660)
        freed_disk = sum(r.get("freed", 0) for r in results["junk"])
        ram_gain = max(0, after.ram_available - before.ram_available)
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(anchor="w", padx=28, pady=(26, 0))
        dots(head, "DONE", 4.6, WHITE, BG, gap=1.1).pack(side="left")
        dots(head, ".", 4.6, RED, BG, gap=1.1).pack(side="left", padx=(4, 0))
        caps(win, "Here's the difference").pack(anchor="w", padx=28, pady=(10, 0))

        tiles = ctk.CTkFrame(win, fg_color="transparent")
        tiles.pack(fill="x", padx=24, pady=16)
        tiles.grid_columnconfigure((0, 1, 2), weight=1, uniform="t")
        for i, (title, big, small, color) in enumerate((
            ("RAM freed", fmt_bytes(ram_gain),
             f"{fmt_bytes(before.ram_available)} > {fmt_bytes(after.ram_available)} free", RED),
            ("Disk freed", fmt_bytes(freed_disk), f"{fmt_bytes(after.disk_free)} free now", WHITE),
            ("RAM used", f"{after.ram_used_pct:.0f}%", f"was {before.ram_used_pct:.0f}%", WHITE),
        )):
            t = card(tiles)
            t.grid(row=0, column=i, sticky="nsew", padx=5)
            caps(t, title).pack(anchor="w", padx=20, pady=(18, 10))
            dots(t, big, 3.6, color, CARD, gap=0.9).pack(anchor="w", padx=20)
            caps(t, small, DIM, 10).pack(anchor="w", padx=20, pady=(10, 18))

        white_button(win, "Done", win.destroy, width=140).pack(side="bottom", pady=(0, 22))
        body = ctk.CTkScrollableFrame(win, fg_color=CARD, corner_radius=18, border_width=1, border_color=LINE,
                                      scrollbar_button_color=LINE)
        body.pack(fill="both", expand=True, padx=28, pady=(0, 16))

        def line(text, color=TEXT, head=False, pad=2):
            if head:
                caps(body, text, MUTED, 11).pack(anchor="w", padx=14, pady=pad)
            else:
                label(body, text, 13, color=color, anchor="w", justify="left", wraplength=620).pack(
                    anchor="w", padx=14, pady=pad)

        if results["programs"]:
            line("Apps", head=True, pad=(14, 4))
            for r in results["programs"]:
                bits = []
                if r["closed"]:
                    bits.append(f"{r['closed']} closed")
                if r["forced"]:
                    bits.append(f"{r['forced']} force-closed")
                if r["still_running"]:
                    bits.append(f"{r['still_running']} still running")
                line(f"●  {r['name']}: " + (", ".join(bits) or "already closed"),
                     RED if r["still_running"] else TEXT)
                if r["still_running"]:
                    line("    It may be waiting for you to save. Check its window, or turn on force-close.", MUTED)
        if results["junk"]:
            line("Files", head=True, pad=(14, 4))
            for r in results["junk"]:
                if r.get("skipped"):
                    line(f"●  {r['title']}: skipped ({r['skipped']})", RED)
                else:
                    extra = f"  /  {r['failed']} in use, skipped" if r.get("failed") else ""
                    line(f"●  {r['title']}: {r['deleted']} deleted, {fmt_bytes(r['freed'])} freed{extra}")
        if results["purge"]:
            ok, msg = results["purge"]
            line("Memory cache", head=True, pad=(14, 4))
            line("●  " + msg, TEXT if ok else RED)
        line("Saved to History.", DIM, pad=(14, 14))


def _self_test(app: App):
    """EXHALE_SELFTEST=<file>: open, wait for the first scan, record what was found, then close.
    Used by the automated Windows build to prove the .exe really starts."""
    out = os.environ.get("EXHALE_SELFTEST")
    started = time.time()

    def check():
        if (app.busy or not app.groups) and time.time() - started < 90:
            app.after(500, check)
            return
        ov = app.overview
        lines = [
            "OK" if app.groups else "NO-SCAN",
            f"admin={core.is_admin()}",
            f"apps={len(app.groups)}",
            f"drives={[(d.letter, d.label, d.kind, d.is_system) for d in (ov.drives if ov else [])]}",
            f"junk={[(t.key, len(t.files), t.size, t.unavailable) for t in app.junk]}",
            f"startup={len(app.startup)}",
            f"standby={ov.standby if ov else None}",
        ]
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        app.after(3000, app.destroy)  # leave a moment for a screenshot

    app.after(500, check)


def main():
    try:
        app = App()
        if os.environ.get("EXHALE_SELFTEST"):
            _self_test(app)
        app.mainloop()
    except Exception:
        text = traceback.format_exc()
        core.log.error("Fatal error: %s", text)
        try:
            from tkinter import messagebox
            messagebox.showerror(core.APP_NAME, "Exhale couldn't start:\n\n" + text[-1500:]
                                 + "\n\nDetails were saved to " + core.LOG_PATH)
        except Exception:
            print(text)
        sys.exit(1)


if __name__ == "__main__":
    main()
