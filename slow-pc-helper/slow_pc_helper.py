"""
Slow PC Helper - a modern dark windowed app that shows what is slowing your
PC down and, only after you review and confirm, clears what you selected.

Run:  py slow_pc_helper.py     (or double-click "Start Slow PC Helper.bat")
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

# ---------------------------------------------------------------- theme
ctk.set_appearance_mode("dark")

BG = "#0d1016"          # window background
SIDE = "#12161e"        # sidebar
CARD = "#181d27"        # cards
CARD2 = "#202634"       # raised / selected
LINE = "#283043"        # borders, gauge track
TEXT = "#eaeef6"
MUTED = "#8a93a8"
DIM = "#596179"
ACCENT = "#7c5cff"
ACCENT_H = "#6948f0"
BLUE = "#4f8cff"
GOOD, WARN, BAD = "#2fd47a", "#f5b041", "#ff5d6c"
FONT = "Segoe UI" if core.IS_WINDOWS else "DejaVu Sans"
MONO = "Consolas" if core.IS_WINDOWS else "DejaVu Sans Mono"

_fonts: dict = {}


def F(size: int, weight: str = "normal") -> ctk.CTkFont:
    key = (size, weight)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=FONT, size=size, weight=weight)
    return _fonts[key]


def level_color(pct: float, warn=75, bad=90) -> str:
    return BAD if pct >= bad else WARN if pct >= warn else GOOD


def card(master, **kw) -> ctk.CTkFrame:
    kw.setdefault("fg_color", CARD)
    kw.setdefault("corner_radius", 14)
    return ctk.CTkFrame(master, **kw)


def label(master, text="", size=13, weight="normal", color=TEXT, **kw) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, font=F(size, weight), text_color=color, **kw)


def pill(master, text, color) -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=f"  {text}  ", font=F(11, "bold"), text_color=color,
                        fg_color=CARD2, corner_radius=10, height=22)


def primary_button(master, text, command, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 42)
    return ctk.CTkButton(master, text=text, command=command, fg_color=ACCENT, hover_color=ACCENT_H,
                         font=F(14, "bold"), corner_radius=12, **kw)


def ghost_button(master, text, command, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 36)
    return ctk.CTkButton(master, text=text, command=command, fg_color=CARD2, hover_color=LINE,
                         text_color=TEXT, font=F(13), corner_radius=10, **kw)


# ---------------------------------------------------------------- gauge
class Gauge(ctk.CTkFrame):
    """Card with a round ring gauge."""

    SIZE = 132
    RING = 12

    def __init__(self, master, title):
        super().__init__(master, fg_color=CARD, corner_radius=16)
        label(self, title, 12, "bold", MUTED).pack(anchor="w", padx=16, pady=(14, 0))
        self.scale = ctk.ScalingTracker.get_widget_scaling(self)
        s = int(self.SIZE * self.scale)
        self.canvas = tk.Canvas(self, width=s, height=s, bg=CARD, highlightthickness=0, bd=0)
        self.canvas.pack(pady=(6, 2))
        self.detail = label(self, "", 12, color=MUTED, justify="center")
        self.detail.pack(pady=(0, 14), padx=10)
        self._paint(0, "–", "", LINE)

    def _paint(self, pct, big, small, color):
        c, s, r = self.canvas, int(self.SIZE * self.scale), int(self.RING * self.scale)
        c.delete("all")
        pad = r // 2 + 3
        box = (pad, pad, s - pad, s - pad)
        c.create_oval(*box, outline=LINE, width=r)
        pct = max(0.0, min(100.0, pct))
        if pct >= 99.9:
            c.create_oval(*box, outline=color, width=r)
        elif pct > 0:
            c.create_arc(*box, start=90, extent=-3.6 * pct, style="arc", outline=color, width=r)
        c.create_text(s / 2, s / 2 - 6 * self.scale, text=big, fill=TEXT,
                      font=(FONT, int(-24 * self.scale), "bold"))
        c.create_text(s / 2, s / 2 + 18 * self.scale, text=small, fill=MUTED, font=(FONT, int(-12 * self.scale)))

    def set(self, pct, big, small, detail, color):
        self._paint(pct, big, small, color)
        self.detail.configure(text=detail)


# ---------------------------------------------------------------- app
class App(ctk.CTk):
    PAGES = (("home", "⌂   Home"), ("apps", "▦   Apps"), ("junk", "♲   Junk files"),
             ("memory", "◎   Memory"), ("startup", "⏻   Startup"), ("history", "☰   History"))

    PAGE_TEXT = {
        "home": ("Overview", "How your PC is doing right now"),
        "apps": ("Apps", "Running programs, heaviest first. Tick the ones to close."),
        "junk": ("Junk files", "Temporary files and caches that are safe to delete"),
        "memory": ("Memory cache", "What Windows keeps in spare RAM, and clearing it"),
        "startup": ("Startup apps", "Programs that launch when you sign in"),
        "history": ("History", "Everything this app has done"),
    }

    def __init__(self):
        super().__init__(fg_color=BG)
        self.title(core.APP_NAME + ("  (Administrator)" if core.is_admin() else ""))
        self.geometry("1220x800")
        self.minsize(1040, 680)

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
        core.log.info("App started (admin=%s)", core.is_admin())

    # ------------------------------------------------------------ layout
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=SIDE, corner_radius=0, width=230)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        sb.pack_propagate(False)
        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=18, pady=(24, 28))
        ctk.CTkLabel(logo, text="⚡", font=F(20, "bold"), text_color="#ffffff", fg_color=ACCENT,
                     corner_radius=10, width=42, height=42).pack(side="left")
        txt = ctk.CTkFrame(logo, fg_color="transparent")
        txt.pack(side="left", padx=12)
        label(txt, "Slow PC Helper", 15, "bold", height=20).pack(anchor="w")
        label(txt, "Speed up, safely", 11, color=MUTED, height=16).pack(anchor="w")

        self.nav: dict = {}
        for key, text in self.PAGES:
            b = ctk.CTkButton(sb, text=text, anchor="w", height=44, corner_radius=10, font=F(14),
                              fg_color="transparent", hover_color=CARD, text_color=MUTED,
                              command=lambda k=key: self.show_page(k))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[key] = b

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=14, pady=18)
        if core.is_admin():
            pill(bottom, "✔ Running as admin", GOOD).pack(anchor="w")
        elif core.IS_WINDOWS:
            label(bottom, "Some extras need admin rights.", 11, color=MUTED, wraplength=190,
                  justify="left").pack(anchor="w")
            ghost_button(bottom, "Restart as admin", self.restart_admin).pack(fill="x", pady=(6, 0))

    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(main, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=28, pady=(22, 10))
        top.grid_columnconfigure(0, weight=1)
        self.page_title = label(top, "", 26, "bold", height=34)
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_sub = label(top, "", 13, color=MUTED, height=18)
        self.page_sub.grid(row=1, column=0, sticky="w")
        right = ctk.CTkFrame(top, fg_color="transparent")
        right.grid(row=0, column=1, rowspan=2, sticky="e")
        self.status_lbl = label(right, "", 12, color=MUTED)
        self.status_lbl.pack(side="left", padx=12)
        self.spinner = ctk.CTkProgressBar(right, width=90, height=6, mode="indeterminate",
                                          progress_color=ACCENT, fg_color=LINE)
        self.scan_btn = ghost_button(right, "↻  Scan again", self.scan, width=130)
        self.scan_btn.pack(side="left")

        self.container = ctk.CTkFrame(main, fg_color="transparent")
        self.container.grid(row=1, column=0, sticky="nsew", padx=28)
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        # bottom action bar (shared by every page)
        bar = card(main, corner_radius=16)
        bar.grid(row=2, column=0, sticky="ew", padx=28, pady=(12, 22))
        bar.grid_columnconfigure(0, weight=1)
        self.summary_lbl = label(bar, "Nothing selected yet.", 13, color=MUTED, anchor="w")
        self.summary_lbl.grid(row=0, column=0, sticky="w", padx=20, pady=14)
        self.clear_btn = ghost_button(bar, "Clear selection", self.clear_selection, width=130)
        self.clear_btn.grid(row=0, column=1, padx=6)
        self.clean_btn = primary_button(bar, "Review & Clean  →", self.review, width=190)
        self.clean_btn.grid(row=0, column=2, padx=(6, 14), pady=10)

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
            b.configure(fg_color=CARD2 if active else "transparent", text_color=TEXT if active else MUTED,
                        font=F(14, "bold" if active else "normal"))
        title, sub = self.PAGE_TEXT[key]
        self.page_title.configure(text=title)
        self.page_sub.configure(text=sub)
        if key == "history":
            self._load_log()

    # ------------------------------------------------------------- pages
    def _build_home(self):
        page = ctk.CTkScrollableFrame(self.container, fg_color="transparent", scrollbar_button_color=LINE)
        page.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="g")
        self.g_ram = Gauge(page, "MEMORY (RAM)")
        self.g_cpu = Gauge(page, "CPU")
        self.g_disk = Gauge(page, "DISK " + core.system_drive().rstrip("\\"))
        self.g_swap = Gauge(page, "PAGE FILE")
        for i, g in enumerate((self.g_ram, self.g_cpu, self.g_disk, self.g_swap)):
            g.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7), pady=(4, 14))

        hero = card(page, border_width=1, border_color=LINE)
        hero.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 14))
        hero.grid_columnconfigure(0, weight=1)
        self.verdict_box = ctk.CTkFrame(hero, fg_color="transparent")
        self.verdict_box.grid(row=0, column=0, sticky="nsew", padx=22, pady=20)
        label(self.verdict_box, "Scanning your PC…", 15, color=MUTED).pack(anchor="w")
        btns = ctk.CTkFrame(hero, fg_color="transparent")
        btns.grid(row=0, column=1, padx=22, pady=20, sticky="e")
        self.boost_btn = primary_button(btns, "⚡  Quick Boost", self.quick_boost, width=220, height=56)
        self.boost_btn.configure(font=F(17, "bold"))
        self.boost_btn.pack()
        label(btns, "You'll see everything before it runs", 11, color=MUTED).pack(pady=(6, 0))

        heavy = card(page)
        heavy.grid(row=2, column=0, columnspan=4, sticky="ew")
        head = ctk.CTkFrame(heavy, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(16, 6))
        label(head, "Using the most memory", 15, "bold").pack(side="left")
        ctk.CTkButton(head, text="See all apps →", command=lambda: self.show_page("apps"), width=120,
                      fg_color="transparent", hover_color=CARD2, text_color=BLUE, font=F(13)).pack(side="right")
        self.heavy_box = ctk.CTkFrame(heavy, fg_color="transparent")
        self.heavy_box.pack(fill="x", padx=22, pady=(0, 18))
        self.heavy_box.grid_columnconfigure(1, weight=1)
        return page

    def _build_apps(self):
        page = ctk.CTkFrame(self.container, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)
        opts = card(page)
        opts.grid(row=0, column=0, sticky="ew", pady=(4, 10))
        sw = dict(progress_color=ACCENT, font=F(13), text_color=TEXT, fg_color=LINE)
        ctk.CTkSwitch(opts, text="Force-close if an app doesn't close in 8 s (unsaved work is lost)",
                      variable=self.force_var, command=self._update_summary, **sw).pack(
            side="left", padx=18, pady=12)
        ctk.CTkSwitch(opts, text="Windows processes", variable=self.show_sys_var,
                      command=self._fill_apps, **sw).pack(side="right", padx=(4, 18))
        ctk.CTkSwitch(opts, text="Small apps", variable=self.show_small_var,
                      command=self._fill_apps, **sw).pack(side="right", padx=4)

        header = ctk.CTkFrame(page, fg_color="transparent", height=20)
        header.grid(row=1, column=0, sticky="ew", padx=(0, 22))
        self._app_cols(header)
        for col, text, sticky in ((1, "APP", "w"), (2, "MEMORY", "w"), (3, "CPU", "e"), (4, "RUNNING", "e"),
                                  (5, "STATUS", "w")):
            label(header, text, 11, "bold", DIM, height=18).grid(row=0, column=col, sticky=sticky, padx=6)
        self.apps_list = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=LINE)
        self.apps_list.grid(row=2, column=0, sticky="nsew")
        self.apps_list.grid_columnconfigure(0, weight=1)
        return page

    @staticmethod
    def _app_cols(frame):
        for col, w, weight in ((0, 50, 0), (1, 260, 1), (2, 180, 0), (3, 70, 0), (4, 100, 0), (5, 130, 0)):
            frame.grid_columnconfigure(col, minsize=w, weight=weight)

    def _build_junk(self):
        page = ctk.CTkScrollableFrame(self.container, fg_color="transparent", scrollbar_button_color=LINE)
        page.grid_columnconfigure(0, weight=1)
        self.junk_list = page
        return page

    def _build_memory(self):
        page = ctk.CTkScrollableFrame(self.container, fg_color="transparent", scrollbar_button_color=LINE)
        page.grid_columnconfigure((0, 1), weight=1, uniform="m")
        self.mem_standby = self._stat_tile(page, "STANDBY CACHE", 0)
        self.mem_free = self._stat_tile(page, "COMPLETELY EMPTY RAM", 1)
        info = card(page)
        info.grid(row=1, column=0, columnspan=2, sticky="ew", pady=14)
        label(info, "How Windows uses RAM", 16, "bold").pack(anchor="w", padx=22, pady=(18, 6))
        for t in (
            "Windows keeps recently used files in spare RAM (the “standby” cache) so apps open faster. "
            "It's handed back instantly when an app needs it, so it doesn't slow your PC down.",
            "Closing a heavy app (Apps page) is what really frees memory.",
            "Clearing the cache makes free RAM jump up and can help some games that stutter after long "
            "sessions. Apps may open a little slower for a while as the cache refills.",
        ):
            label(info, "•  " + t, 13, color=MUTED, wraplength=820, justify="left").pack(
                anchor="w", padx=22, pady=3)
        self.purge_switch = ctk.CTkSwitch(info, text="Clear the standby memory cache when I clean",
                                          variable=self.purge_var, command=self._update_summary,
                                          progress_color=ACCENT, font=F(14, "bold"), text_color=TEXT,
                                          fg_color=LINE)
        self.purge_switch.pack(anchor="w", padx=22, pady=(16, 4))
        self.purge_note = label(info, "", 12, color=WARN)
        self.purge_note.pack(anchor="w", padx=22, pady=(0, 18))
        return page

    def _stat_tile(self, parent, title, col):
        t = card(parent)
        t.grid(row=0, column=col, sticky="ew", padx=(0, 7) if col == 0 else (7, 0), pady=(4, 0))
        label(t, title, 12, "bold", MUTED).pack(anchor="w", padx=22, pady=(18, 0))
        v = label(t, "–", 32, "bold")
        v.pack(anchor="w", padx=22, pady=(0, 18))
        return v

    def _build_startup(self):
        page = ctk.CTkFrame(self.container, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        note = card(page)
        note.grid(row=0, column=0, sticky="ew", pady=(4, 10))
        label(note, "Fewer startup apps means a faster boot and more free RAM. Flip a switch to turn one off. "
                    "It's the same setting Task Manager uses, so you can turn it back on any time. "
                    "Changes apply next time you sign in.", 13, color=MUTED, wraplength=860,
              justify="left").pack(anchor="w", padx=20, pady=14)
        self.startup_list = ctk.CTkScrollableFrame(page, fg_color="transparent", scrollbar_button_color=LINE)
        self.startup_list.grid(row=1, column=0, sticky="nsew")
        self.startup_list.grid_columnconfigure(0, weight=1)
        return page

    def _build_history(self):
        page = card(self.container)
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        self.log_text = ctk.CTkTextbox(page, font=ctk.CTkFont(family=MONO, size=12), fg_color=CARD,
                                       text_color=MUTED, wrap="none", scrollbar_button_color=LINE)
        self.log_text.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 14))
        label(row, core.LOG_PATH, 11, color=DIM).pack(side="left")
        if core.IS_WINDOWS:
            ghost_button(row, "Open folder", lambda: os.startfile(core.app_data_dir()), width=110).pack(side="right")
        ghost_button(row, "Refresh", self._load_log, width=90).pack(side="right", padx=6)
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
                    self.status_lbl.configure(text=payload)
                elif kind == "error":
                    core.log.error("Error: %s", payload)
                    self._set_busy(False)
                    self.message("Something went wrong", payload[-1200:], BAD)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _set_busy(self, busy, text=""):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.boost_btn, self.clean_btn, self.clear_btn):
            b.configure(state=state)
        self.status_lbl.configure(text=text)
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
                       f"{fmt_bytes(used)} of {fmt_bytes(ov.ram_total)}\n{fmt_bytes(ov.ram_available)} available",
                       level_color(ov.ram_used_pct))
        self.g_cpu.set(ov.cpu_pct, f"{ov.cpu_pct:.0f}%", "busy", f"{os.cpu_count()} logical cores\n ",
                       level_color(ov.cpu_pct, 60, 85))
        self.g_disk.set(ov.disk_used_pct, f"{ov.disk_used_pct:.0f}%", "full",
                        f"{fmt_bytes(ov.disk_free)} free\nof {fmt_bytes(ov.disk_total)}",
                        level_color(ov.disk_used_pct, 80, 90))
        if ov.swap_total:
            self.g_swap.set(ov.swap_pct, f"{ov.swap_pct:.0f}%", "used",
                            f"{fmt_bytes(ov.swap_used)} of {fmt_bytes(ov.swap_total)}\n(disk used as RAM)",
                            level_color(ov.swap_pct, 60, 80))
        else:
            self.g_swap.set(0, "Off", "", "No page file\n ", LINE)
        if not verdicts:
            return
        for w in self.verdict_box.winfo_children():
            w.destroy()
        levels = [lv for lv, _ in ov.verdicts]
        worst = "bad" if "bad" in levels else "warn" if "warn" in levels else "ok"
        text, color = {"ok": ("Your PC looks healthy", GOOD), "warn": ("Your PC is a bit busy", WARN),
                       "bad": ("Your PC is under pressure", BAD)}[worst]
        label(self.verdict_box, text, 21, "bold", color).pack(anchor="w", pady=(0, 4))
        icons = {"ok": ("✔", GOOD), "warn": ("▲", WARN), "bad": ("●", BAD)}
        for level, msg in ov.verdicts:
            row = ctk.CTkFrame(self.verdict_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            icon, c = icons[level]
            label(row, icon, 12, "bold", c, width=18).pack(side="left", anchor="n")
            label(row, msg, 13, color=MUTED, wraplength=520, justify="left", anchor="w").pack(
                side="left", padx=6)

    # ------------------------------------------------------- home list
    def _fill_heavy(self):
        for w in self.heavy_box.winfo_children():
            w.destroy()
        top = [g for g in self.groups if g.category != PROTECTED and g.memory > 0][:5]
        if not top:
            label(self.heavy_box, "Nothing heavy running.", 13, color=MUTED).grid(row=0, column=0, sticky="w")
            return
        biggest = max(g.memory for g in top) or 1
        for i, g in enumerate(top):
            label(self.heavy_box, g.display, 13, anchor="w", width=220).grid(row=i, column=0, sticky="w", pady=4)
            bar = ctk.CTkProgressBar(self.heavy_box, height=8, fg_color=LINE,
                                     progress_color=BAD if g.memory > 2 * core.GB else ACCENT)
            bar.set(g.memory / biggest)
            bar.grid(row=i, column=1, sticky="ew", padx=14)
            label(self.heavy_box, fmt_bytes(g.memory), 13, "bold", anchor="e", width=90).grid(row=i, column=2)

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
            label(self.apps_list, f"{hidden} small or Windows processes hidden. Use the switches above to "
                                  "show them.", 12, color=DIM).grid(row=shown, column=0, pady=12)

    def _app_row(self, g: core.ProcGroup, i, now, biggest):
        prot = g.category == PROTECTED
        checked = g.key in self.sel_groups
        row = card(self.apps_list, corner_radius=12, fg_color=CARD2 if checked else CARD,
                   border_width=1, border_color=ACCENT if checked else CARD)
        row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 8))
        self._app_cols(row)
        var = tk.BooleanVar(value=checked)
        if prot:
            label(row, "○", 14, color=DIM).grid(row=0, column=0, rowspan=2, padx=(14, 0))
        else:
            ctk.CTkCheckBox(row, text="", variable=var, width=24, checkbox_width=22, checkbox_height=22,
                            corner_radius=6, fg_color=ACCENT, hover_color=ACCENT_H, border_color=DIM,
                            command=lambda k=g.key, v=var: self._set_app(k, v.get())).grid(
                row=0, column=0, rowspan=2, padx=(16, 0), pady=10)
            self._app_rows[g.key] = row
        name_color = DIM if prot else TEXT
        title = g.display + (f"   ×{g.count}" if g.count > 1 else "")
        label(row, title, 14, "bold", name_color, anchor="w", height=20).grid(
            row=0, column=1, sticky="sw", padx=6, pady=(10, 0))
        label(row, g.reason[0].upper() + g.reason[1:], 11, color=WARN if g.category == CAUTION else DIM,
              anchor="w", height=16).grid(row=1, column=1, sticky="nw", padx=6, pady=(0, 10))
        memf = ctk.CTkFrame(row, fg_color="transparent")
        memf.grid(row=0, column=2, rowspan=2, sticky="w", padx=6)
        label(memf, fmt_bytes(g.memory), 13, "bold", name_color, anchor="w", height=18).pack(anchor="w")
        bar = ctk.CTkProgressBar(memf, height=5, width=150, fg_color=LINE,
                                 progress_color=DIM if prot else (BAD if g.memory > 2 * core.GB else ACCENT))
        bar.set(min(1.0, g.memory / biggest))
        bar.pack(anchor="w", pady=(3, 0))
        label(row, f"{g.cpu:.1f}%", 13, color=WARN if g.cpu >= 20 else name_color).grid(
            row=0, column=3, rowspan=2, sticky="e", padx=6)
        label(row, fmt_duration(now - g.oldest_start), 12, color=MUTED).grid(
            row=0, column=4, rowspan=2, sticky="e", padx=6)
        pc = {PROTECTED: DIM, CAUTION: WARN}.get(g.category, GOOD)
        ptext = {PROTECTED: "Protected", CAUTION: "Careful"}.get(g.category, "Safe to close")
        pill(row, ptext, pc).grid(row=0, column=5, rowspan=2, sticky="w", padx=6)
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
            row.configure(fg_color=CARD2 if on else CARD, border_color=ACCENT if on else CARD)
        self._update_summary()

    # ------------------------------------------------------------ junk
    def _fill_junk(self):
        for w in self.junk_list.winfo_children():
            w.destroy()
        self._junk_rows.clear()
        for i, t in enumerate(self.junk):
            usable = not t.unavailable and t.size > 0
            checked = t.key in self.sel_junk
            row = card(self.junk_list, corner_radius=12, fg_color=CARD2 if checked else CARD,
                       border_width=1, border_color=ACCENT if checked else CARD)
            row.grid(row=i, column=0, sticky="ew", pady=4, padx=(0, 8))
            row.grid_columnconfigure(1, weight=1)
            var = tk.BooleanVar(value=checked)
            if usable:
                ctk.CTkCheckBox(row, text="", variable=var, width=24, checkbox_width=22, checkbox_height=22,
                                corner_radius=6, fg_color=ACCENT, hover_color=ACCENT_H, border_color=DIM,
                                command=lambda k=t.key, v=var: self._set_junk(k, v.get())).grid(
                    row=0, column=0, rowspan=2, padx=(16, 4))
                self._junk_rows[t.key] = row
            else:
                label(row, "–", 14, color=DIM, width=24).grid(row=0, column=0, rowspan=2, padx=(16, 4))
            label(row, t.title, 15, "bold", TEXT if usable else DIM, anchor="w").grid(
                row=0, column=1, sticky="w", padx=8, pady=(12, 0))
            note = t.description
            if t.unavailable:
                note = t.unavailable[0].upper() + t.unavailable[1:] + ". " + note
            elif t.skipped_recent:
                note += f" ({t.skipped_recent} recent file(s) will be kept.)"
            label(row, note, 12, color=WARN if t.unavailable else MUTED, anchor="w", justify="left",
                  wraplength=560).grid(row=1, column=1, sticky="w", padx=8, pady=(0, 12))
            sizef = ctk.CTkFrame(row, fg_color="transparent")
            sizef.grid(row=0, column=2, rowspan=2, padx=10)
            label(sizef, fmt_bytes(t.size) if t.size else "Empty", 18, "bold",
                  TEXT if usable else DIM, anchor="e", height=24).pack(anchor="e")
            if t.special != "recyclebin":
                label(sizef, f"{len(t.files)} files", 11, color=MUTED, anchor="e", height=14).pack(anchor="e")
            if t.files and t.special != "recyclebin":
                ghost_button(row, "View files", lambda tt=t: self.view_files(tt), width=100).grid(
                    row=0, column=3, rowspan=2, padx=(4, 16))
            else:
                ctk.CTkFrame(row, fg_color="transparent", width=100, height=1).grid(
                    row=0, column=3, rowspan=2, padx=(4, 16))

    def _set_junk(self, key, on):
        (self.sel_junk.add if on else self.sel_junk.discard)(key)
        row = self._junk_rows.get(key)
        if row:
            row.configure(fg_color=CARD2 if on else CARD, border_color=ACCENT if on else CARD)
        self._update_summary()

    def view_files(self, t: core.JunkTarget):
        win = self._dialog(f"Files in {t.title}", 920, 580)
        shown = t.files[:2000]
        head = f"{len(t.files)} files  ·  {fmt_bytes(t.size)}  ·  biggest first"
        if len(t.files) > len(shown):
            head += f" (showing first {len(shown)})"
        label(win, t.title, 21, "bold").pack(anchor="w", padx=24, pady=(20, 0))
        label(win, head, 13, color=MUTED).pack(anchor="w", padx=24)
        frame = card(win)
        frame.pack(fill="both", expand=True, padx=24, pady=12)
        st = ttk.Style(win)
        st.theme_use("clam")
        scale = ctk.ScalingTracker.get_widget_scaling(frame)
        st.configure("Dark.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, borderwidth=0,
                     rowheight=int(26 * scale), font=(FONT, 10))
        st.configure("Dark.Treeview.Heading", background=CARD2, foreground=MUTED, borderwidth=0, relief="flat",
                     font=(FONT, 10, "bold"))
        st.map("Dark.Treeview", background=[("selected", CARD2)], foreground=[("selected", TEXT)])
        st.map("Dark.Treeview.Heading", background=[("active", LINE)])
        tv = ttk.Treeview(frame, columns=("size", "path"), show="headings", style="Dark.Treeview")
        tv.heading("size", text="Size")
        tv.heading("path", text="File")
        tv.column("size", width=int(90 * scale), anchor="e", stretch=False)
        tv.column("path", width=int(740 * scale), anchor="w")
        sb = ctk.CTkScrollbar(frame, command=tv.yview, button_color=LINE)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=12)
        sb.pack(side="right", fill="y", padx=4, pady=12)
        for path, size in shown:
            tv.insert("", "end", values=(fmt_bytes(size), path))
        ghost_button(win, "Close", win.destroy, width=110).pack(pady=(0, 18))

    # ---------------------------------------------------------- memory
    def _fill_memory(self):
        ov = self.overview
        if ov is None:
            return
        if ov.standby is not None:
            self.mem_standby.configure(text=fmt_bytes(ov.standby))
        else:
            self.mem_standby.configure(text="Needs admin" if core.IS_WINDOWS else "Windows only")
        self.mem_free.configure(text=fmt_bytes(ov.ram_free))
        can = core.IS_WINDOWS and core.is_admin()
        self.purge_switch.configure(state="normal" if can else "disabled")
        if not can:
            self.purge_var.set(False)
            self.purge_note.configure(text="Needs admin rights. Use “Restart as admin” in the sidebar."
                                      if core.IS_WINDOWS else "Only available on Windows.")
        else:
            self.purge_note.configure(text="")

    # --------------------------------------------------------- startup
    def _fill_startup(self):
        for w in self.startup_list.winfo_children():
            w.destroy()
        if not core.IS_WINDOWS:
            label(self.startup_list, "Startup apps can only be managed on Windows.", 13, color=MUTED).grid(
                row=0, column=0, pady=20)
            return
        if not self.startup:
            label(self.startup_list, "No startup apps found.", 13, color=MUTED).grid(row=0, column=0, pady=20)
            return
        for i, s in enumerate(self.startup):
            row = card(self.startup_list, corner_radius=12)
            row.grid(row=i, column=0, sticky="ew", pady=3, padx=(0, 8))
            row.grid_columnconfigure(0, weight=1)
            label(row, s.name, 14, "bold", anchor="w", height=20).grid(row=0, column=0, sticky="w",
                                                                        padx=20, pady=(10, 0))
            cmd = s.command if len(s.command) < 110 else s.command[:107] + "…"
            label(row, cmd, 11, color=DIM, anchor="w", height=16).grid(row=1, column=0, sticky="w",
                                                                       padx=20, pady=(0, 10))
            label(row, s.source + ("  ·  admin" if s.needs_admin else ""), 12, color=MUTED).grid(
                row=0, column=1, rowspan=2, padx=12)
            var = tk.BooleanVar(value=s.enabled)
            state = label(row, "On" if s.enabled else "Off", 12, "bold", GOOD if s.enabled else DIM, width=30)
            state.grid(row=0, column=2, rowspan=2)
            ctk.CTkSwitch(row, text="", variable=var, width=50, progress_color=ACCENT, fg_color=LINE,
                          command=lambda it=s, v=var, lb=state: self._toggle_startup(it, v, lb)).grid(
                row=0, column=3, rowspan=2, padx=(4, 16))

    def _toggle_startup(self, item, var, lbl):
        ok, msg = core.set_startup_enabled(item, var.get())
        if not ok:
            var.set(item.enabled)
            self.message("Couldn't change that startup app", f"{item.name}: {msg}", WARN)
        lbl.configure(text="On" if item.enabled else "Off", text_color=GOOD if item.enabled else DIM)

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
            parts.append(f"{n} app{'s' if n > 1 else ''} (~{fmt_bytes(sum(g.memory for g in groups))})")
        if junk:
            parts.append(f"{fmt_bytes(sum(t.size for t in junk))} of junk files")
        if purge:
            parts.append("memory cache")
        if parts:
            self.summary_lbl.configure(text="Selected:   " + "   ·   ".join(parts), text_color=TEXT)
        else:
            self.summary_lbl.configure(text="Nothing selected yet. Tick items on any page, or try Quick Boost.",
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

    def message(self, title, text, color=TEXT):
        win = self._dialog(title, 520, 280)
        label(win, title, 18, "bold", color).pack(anchor="w", padx=24, pady=(22, 8))
        label(win, text, 13, color=MUTED, wraplength=460, justify="left").pack(anchor="w", padx=24)
        primary_button(win, "OK", win.destroy, width=110, height=38).pack(side="bottom", pady=20)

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
        win = self._dialog("Review before cleaning", 760, 680)
        label(win, "Review before cleaning", 22, "bold").pack(anchor="w", padx=26, pady=(22, 0))
        label(win, "Nothing has changed yet. This is exactly what will happen.", 13, color=MUTED).pack(
            anchor="w", padx=26)

        foot = card(win, corner_radius=14)
        foot.pack(side="bottom", fill="x", padx=24, pady=(0, 20))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent", scrollbar_button_color=LINE)
        body.pack(fill="both", expand=True, padx=20, pady=12)

        def section(title, icon):
            label(body, f"{icon}   {title}", 15, "bold").pack(anchor="w", pady=(10, 6), padx=4)
            box = card(body, corner_radius=12)
            box.pack(fill="x", padx=4)
            return box

        def item(box, left, right="", note="", note_color=MUTED):
            r = ctk.CTkFrame(box, fg_color="transparent")
            r.pack(fill="x", padx=16, pady=(8, 0 if note else 8))
            label(r, left, 13, anchor="w").pack(side="left")
            if right:
                label(r, right, 13, "bold", anchor="e").pack(side="right")
            if note:
                label(box, note, 12, color=note_color, anchor="w", justify="left", wraplength=620).pack(
                    anchor="w", padx=16, pady=(0, 8))

        def hint(text, color=MUTED):
            label(body, text, 12, color=color, wraplength=660, justify="left").pack(anchor="w", padx=8, pady=(6, 0))

        ram_est = disk_est = 0
        if groups:
            n = len(groups)
            box = section(f"Close {n} app{'s' if n > 1 else ''}", "▦")
            for g in groups:
                ram_est += g.memory
                warn = (f"▲ {g.reason[0].upper() + g.reason[1:]}. Save your work first."
                        if g.category == CAUTION else "")
                item(box, g.display + (f"  ({g.count} processes)" if g.count > 1 else ""),
                     "~" + fmt_bytes(g.memory), warn, WARN)
            if self.force_var.get():
                hint("Apps that don't close within 8 seconds will be FORCE-closed (unsaved work lost).", WARN)
            else:
                hint("Apps are asked to close normally. If one asks “Save changes?”, answer it.")
        if junk:
            box = section("Delete junk files", "♲")
            for t in junk:
                disk_est += t.size
                ex = ""
                if t.special != "recyclebin" and t.files:
                    ex = "e.g.  " + "\n         ".join(p for p, _ in t.files[:2])
                item(box, t.title + ("" if t.special == "recyclebin" else f"  ({len(t.files)} files)"),
                     fmt_bytes(t.size), ex, DIM)
            hint("Files in use are skipped automatically.")
        if purge:
            box = section("Clear memory cache", "◎")
            sbs = self.overview.standby if self.overview else None
            item(box, "Windows standby cache", "~" + fmt_bytes(sbs) if sbs else "",
                 "Raises free RAM. Apps may reopen a little slower for a while.")
        if quick and not groups:
            heavy = [g for g in self.groups if g.category != PROTECTED][:3]
            if heavy:
                box = section("Tip: these use the most memory (not selected)", "ℹ")
                for g in heavy:
                    item(box, g.display, fmt_bytes(g.memory))
                hint("Closing one of these frees far more RAM. Tick them on the Apps page.")

        txt = f"Expected:  ~{fmt_bytes(ram_est)} RAM   ·   {fmt_bytes(disk_est)} disk"
        if purge:
            txt += "   ·   + cache"
        label(foot, txt, 14, "bold", BLUE).pack(side="left", padx=20, pady=14)

        def go():
            win.destroy()
            self.clean(groups, junk, purge)

        primary_button(foot, "Clean now", go, width=140).pack(side="right", padx=(6, 14), pady=10)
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
        win = self._dialog("Done", 740, 640)
        freed_disk = sum(r.get("freed", 0) for r in results["junk"])
        ram_gain = max(0, after.ram_available - before.ram_available)
        label(win, "✔  All done", 24, "bold", GOOD).pack(anchor="w", padx=26, pady=(22, 2))
        label(win, "Here's the difference.", 13, color=MUTED).pack(anchor="w", padx=26)

        tiles = ctk.CTkFrame(win, fg_color="transparent")
        tiles.pack(fill="x", padx=22, pady=14)
        tiles.grid_columnconfigure((0, 1, 2), weight=1, uniform="t")
        for i, (title, big, small, color) in enumerate((
            ("RAM FREED", fmt_bytes(ram_gain),
             f"{fmt_bytes(before.ram_available)} → {fmt_bytes(after.ram_available)} free", ACCENT),
            ("DISK FREED", fmt_bytes(freed_disk), f"{fmt_bytes(after.disk_free)} free now", BLUE),
            ("RAM USED", f"{after.ram_used_pct:.0f}%", f"was {before.ram_used_pct:.0f}%",
             level_color(after.ram_used_pct)),
        )):
            t = card(tiles)
            t.grid(row=0, column=i, sticky="nsew", padx=4)
            label(t, title, 11, "bold", MUTED).pack(anchor="w", padx=18, pady=(16, 0))
            label(t, big, 28, "bold", color).pack(anchor="w", padx=18)
            label(t, small, 11, color=MUTED).pack(anchor="w", padx=18, pady=(0, 16))

        primary_button(win, "Done", win.destroy, width=140).pack(side="bottom", pady=(0, 20))
        body = ctk.CTkScrollableFrame(win, fg_color=CARD, corner_radius=14, scrollbar_button_color=LINE)
        body.pack(fill="both", expand=True, padx=26, pady=(0, 14))

        def line(text, color=TEXT, bold=False, pad=2):
            label(body, text, 13, "bold" if bold else "normal", color, anchor="w", justify="left",
                  wraplength=620).pack(anchor="w", padx=12, pady=pad)

        if results["programs"]:
            line("Apps", bold=True, pad=(12, 2))
            for r in results["programs"]:
                bits = []
                if r["closed"]:
                    bits.append(f"{r['closed']} closed")
                if r["forced"]:
                    bits.append(f"{r['forced']} force-closed")
                if r["still_running"]:
                    bits.append(f"{r['still_running']} still running")
                line(f"•  {r['name']}: " + (", ".join(bits) or "already closed"),
                     WARN if r["still_running"] else TEXT)
                if r["still_running"]:
                    line("    It may be waiting for you to save. Check its window, or turn on force-close.", MUTED)
        if results["junk"]:
            line("Files", bold=True, pad=(12, 2))
            for r in results["junk"]:
                if r.get("skipped"):
                    line(f"•  {r['title']}: skipped ({r['skipped']})", WARN)
                else:
                    extra = f"  ·  {r['failed']} in use, skipped" if r.get("failed") else ""
                    line(f"•  {r['title']}: {r['deleted']} deleted, {fmt_bytes(r['freed'])} freed{extra}")
        if results["purge"]:
            ok, msg = results["purge"]
            line("Memory cache", bold=True, pad=(12, 2))
            line("•  " + msg, TEXT if ok else WARN)
        line("Saved to History.", MUTED, pad=(12, 12))


def main():
    try:
        app = App()
    except tk.TclError as e:
        print("Could not open a window:", e)
        sys.exit(1)
    app.mainloop()


if __name__ == "__main__":
    main()
