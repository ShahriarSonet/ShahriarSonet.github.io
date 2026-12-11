"""
Slow PC Helper - a windowed app that shows what is slowing your PC down
and, only after you review and confirm, clears what you selected.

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
from tkinter import messagebox, ttk

import core
from core import CAUTION, PROTECTED, fmt_bytes, fmt_duration

if core.IS_WINDOWS:
    try:  # crisp text on high-DPI screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

BG = "#f3f3f3"
CARD = "#ffffff"
TEXT = "#1a1a1a"
MUTED = "#616161"
ACCENT = "#0067c0"
GOOD, WARN, BAD = "#0f7b0f", "#c27c00", "#c42b1c"
FONT = "Segoe UI" if core.IS_WINDOWS else "DejaVu Sans"
CHECKED, UNCHECKED, LOCKED = "\u2611", "\u2610", "\u2298"
SCALE = 1.0  # set from the screen DPI at start-up


def px(n: float) -> int:
    """Scale a pixel size for high-DPI screens (125%, 150% ...)."""
    return int(round(n * SCALE))


def level_color(pct: float, warn=75, bad=90) -> str:
    return BAD if pct >= bad else WARN if pct >= warn else GOOD


class StatCard(tk.Frame):
    """A small white card: title, big value, colored bar, detail line."""

    def __init__(self, master, title):
        super().__init__(master, bg=CARD, highlightthickness=1, highlightbackground="#e0e0e0")
        tk.Label(self, text=title, bg=CARD, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=12, pady=(10, 0))
        self.value = tk.Label(self, text="-", bg=CARD, fg=TEXT, font=(FONT, 18, "bold"))
        self.value.pack(anchor="w", padx=12)
        self.bar = tk.Canvas(self, height=px(8), bg="#e6e6e6", highlightthickness=0)
        self.bar.pack(fill="x", padx=12, pady=(2, 4))
        self.detail = tk.Label(self, text="", bg=CARD, fg=MUTED, font=(FONT, 9), justify="left")
        self.detail.pack(anchor="w", padx=12, pady=(0, 10))
        self._pct, self._color = 0, GOOD
        self.bar.bind("<Configure>", lambda e: self._draw())

    def set(self, value, pct, detail, color):
        self.value.config(text=value)
        self.detail.config(text=detail)
        self._pct, self._color = pct, color
        self._draw()

    def _draw(self):
        self.bar.delete("all")
        w = self.bar.winfo_width()
        self.bar.create_rectangle(0, 0, w * max(0, min(100, self._pct)) / 100, px(8), fill=self._color, width=0)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        global SCALE
        try:  # Tk reports pixels per point; 96 DPI = 1.333
            SCALE = max(1.0, float(self.tk.call("tk", "scaling")) / (96 / 72))
        except tk.TclError:
            SCALE = 1.0
        self.title(core.APP_NAME + ("  (Administrator)" if core.is_admin() else ""))
        self.geometry(f"{px(1100)}x{px(760)}")
        self.minsize(px(900), px(620))
        self.configure(bg=BG)
        self._setup_style()

        self.groups: list[core.ProcGroup] = []
        self.junk: list[core.JunkTarget] = []
        self.startup: list[core.StartupItem] = []
        self.sel_groups: set[str] = set()
        self.sel_junk: set[str] = set()
        self.force_var = tk.BooleanVar(value=False)
        self.purge_var = tk.BooleanVar(value=False)
        self.show_protected_var = tk.BooleanVar(value=True)
        self.overview: core.Overview | None = None
        self.busy = False
        self.q: queue.Queue = queue.Queue()

        self._build()
        self.after(100, self._poll_queue)
        self.after(200, self.scan)
        self.after(3000, self._refresh_stats)
        core.log.info("App started (admin=%s)", core.is_admin())

    # ------------------------------------------------------------------ UI
    def _setup_style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista" if core.IS_WINDOWS else "clam")
        except tk.TclError:
            st.theme_use("clam")
        st.configure(".", font=(FONT, 10))
        st.configure("Treeview", rowheight=px(28), font=(FONT, 10))
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        st.configure("TNotebook.Tab", padding=(14, 6), font=(FONT, 10))
        st.configure("Accent.TButton", font=(FONT, 11, "bold"), padding=(16, 8))
        st.configure("Big.TButton", font=(FONT, 10), padding=(12, 6))

    def _build(self):
        # Header
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text=core.APP_NAME, bg=BG, fg=TEXT, font=(FONT, 20, "bold")).pack(side="left")
        self.status_lbl = tk.Label(head, text="", bg=BG, fg=MUTED, font=(FONT, 10))
        self.status_lbl.pack(side="left", padx=14, pady=(8, 0))
        if core.IS_WINDOWS and not core.is_admin():
            ttk.Button(head, text="Restart as admin", style="Big.TButton",
                       command=self.restart_admin).pack(side="right", padx=(6, 0))
        self.quick_btn = ttk.Button(head, text="⚡ Quick Boost", style="Big.TButton", command=self.quick_boost)
        self.quick_btn.pack(side="right", padx=(6, 0))
        self.scan_btn = ttk.Button(head, text="\u21BB Scan again", style="Big.TButton", command=self.scan)
        self.scan_btn.pack(side="right")

        # Stat cards
        cards = tk.Frame(self, bg=BG)
        cards.pack(fill="x", padx=18, pady=4)
        self.card_ram = StatCard(cards, "MEMORY (RAM)")
        self.card_cpu = StatCard(cards, "CPU")
        self.card_disk = StatCard(cards, "DISK " + core.system_drive())
        self.card_swap = StatCard(cards, "PAGE FILE (disk used as RAM)")
        for i, c in enumerate((self.card_ram, self.card_cpu, self.card_disk, self.card_swap)):
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            cards.columnconfigure(i, weight=1)

        # Verdict
        self.verdict = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground="#e0e0e0")
        self.verdict.pack(fill="x", padx=18, pady=8)
        tk.Label(self.verdict, text="Scanning your PC…", bg=CARD, fg=MUTED, font=(FONT, 10)).pack(
            anchor="w", padx=12, pady=8)

        # Footer (packed before notebook so it stays visible)
        foot = tk.Frame(self, bg=BG)
        foot.pack(side="bottom", fill="x", padx=18, pady=(4, 14))
        self.summary_lbl = tk.Label(foot, text="Nothing selected yet.", bg=BG, fg=TEXT, font=(FONT, 10))
        self.summary_lbl.pack(side="left")
        self.clean_btn = ttk.Button(foot, text="Review & Clean…", style="Accent.TButton", command=self.review)
        self.clean_btn.pack(side="right")

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=18, pady=(0, 4))
        self._build_programs_tab()
        self._build_junk_tab()
        self._build_memory_tab()
        self._build_startup_tab()
        self._build_log_tab()

    def _tab(self, title):
        f = tk.Frame(self.nb, bg=CARD)
        self.nb.add(f, text=title)
        return f

    def _hint(self, parent, text, side="top"):
        tk.Label(parent, text=text, bg=CARD, fg=MUTED, font=(FONT, 9), justify="left", wraplength=px(1000)).pack(
            side=side, anchor="w", padx=10, pady=(8, 4))

    def _tree(self, parent, cols):
        frame = tk.Frame(parent, bg=CARD)
        frame.pack(fill="both", expand=True, padx=10, pady=4)
        tv = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for key, title, width, anchor in cols:
            tv.heading(key, text=title)
            tv.column(key, width=px(width), anchor=anchor, stretch=key in ("note", "cmd", "name", "title"))
        sb = ttk.Scrollbar(frame, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tv.tag_configure("protected", foreground="#9e9e9e")
        tv.tag_configure("caution", foreground=WARN)
        tv.tag_configure("off", foreground="#9e9e9e")
        tv.tag_configure("checked", background="#e5f1fb")
        return tv

    def _build_programs_tab(self):
        t = self._tab("  Programs  ")
        self._hint(t, "Programs running right now, heaviest first. Click a row to tick it for closing. "
                      "Programs are asked to close normally (like clicking X), so they can save. "
                      "Greyed rows are part of Windows and are protected. Orange rows need care (see the note).")
        opts = tk.Frame(t, bg=CARD)
        opts.pack(fill="x", padx=10)
        ttk.Checkbutton(opts, text="If a program hasn't closed after 8 seconds, force it to close "
                                   "(unsaved work in it will be lost)", variable=self.force_var,
                        command=self._update_summary).pack(side="left")
        ttk.Checkbutton(opts, text="Show Windows/system processes", variable=self.show_protected_var,
                        command=self._fill_programs).pack(side="right")
        self._hint(t, "Memory is approximate: Windows shares some memory between processes, "
                      "so totals for multi-process apps (like browsers) can be a bit higher than reality.",
                   side="bottom")
        self.tv_prog = self._tree(t, [
            ("sel", "", 44, "center"), ("name", "Program", 220, "w"), ("count", "Processes", 95, "center"),
            ("mem", "Memory", 100, "e"), ("cpu", "CPU", 70, "e"), ("age", "Running for", 110, "e"),
            ("status", "Status", 110, "w"), ("note", "Note", 300, "w")])
        self.tv_prog.bind("<Button-1>", self._toggle_program)
        self.tv_prog.bind("<space>", lambda e: self._toggle_program(None))

    def _build_junk_tab(self):
        t = self._tab("  Junk files  ")
        self._hint(t, "Temporary files and caches that are safe to delete. Click a row to tick it. "
                      "Use 'View files' to see exactly which files would be deleted. "
                      "Files in use are skipped automatically.")
        row = tk.Frame(t, bg=CARD)
        row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        self.tv_junk = self._tree(t, [
            ("sel", "", 44, "center"), ("title", "Location", 260, "w"), ("files", "Files", 90, "e"),
            ("size", "Size", 100, "e"), ("note", "Details", 460, "w")])
        self.tv_junk.bind("<Button-1>", self._toggle_junk)
        self.tv_junk.bind("<Double-1>", lambda e: "break")
        ttk.Button(row, text="View files…", command=self.view_junk_files).pack(side="left")
        self.junk_desc = tk.Label(row, text="", bg=CARD, fg=MUTED, font=(FONT, 9), justify="left", wraplength=px(850))
        self.junk_desc.pack(side="left", padx=10)

    def _build_memory_tab(self):
        t = self._tab("  Memory cache  ")
        txt = (
            "How Windows uses RAM\n\n"
            "Windows keeps recently used files in spare RAM (the 'standby' cache) so programs open faster. "
            "This memory is handed back instantly whenever a program needs it, so it does NOT slow your PC down. "
            "That's why the Programs tab matters most: closing a heavy program is what really frees memory.\n\n"
            "Clearing the standby cache makes 'free' RAM jump up, and it can help in a few cases "
            "(for example some games that stutter after long sessions). The downside: "
            "apps may open a little slower for a while as the cache refills.\n"
        )
        tk.Label(t, text=txt, bg=CARD, fg=TEXT, font=(FONT, 10), justify="left", wraplength=px(980)).pack(
            anchor="w", padx=16, pady=(14, 6))
        self.mem_info = tk.Label(t, text="", bg=CARD, fg=TEXT, font=(FONT, 11, "bold"), justify="left")
        self.mem_info.pack(anchor="w", padx=16, pady=6)
        self.purge_chk = ttk.Checkbutton(t, text="Clear the standby memory cache (needs admin)",
                                         variable=self.purge_var, command=self._update_summary)
        self.purge_chk.pack(anchor="w", padx=16, pady=6)

    def _build_startup_tab(self):
        t = self._tab("  Startup apps  ")
        self._hint(t, "Apps that start automatically when you sign in. Fewer startup apps means a faster boot "
                      "and more free RAM. This uses the same switch as Task Manager's Startup tab, so you can "
                      "turn any of them back on at any time. Changes apply the next time you sign in.")
        row = tk.Frame(t, bg=CARD)
        row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        self.tv_start = self._tree(t, [
            ("name", "Name", 220, "w"), ("state", "Status", 90, "center"), ("src", "Where", 170, "w"),
            ("cmd", "Command", 520, "w")])
        self.tv_start.configure(selectmode="extended")
        ttk.Button(row, text="Disable selected", command=lambda: self.set_startup(False)).pack(side="left")
        ttk.Button(row, text="Enable selected", command=lambda: self.set_startup(True)).pack(side="left", padx=6)

    def _build_log_tab(self):
        t = self._tab("  History  ")
        self._hint(t, "Everything this app has done is written to: " + core.LOG_PATH)
        row = tk.Frame(t, bg=CARD)
        row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        frame = tk.Frame(t, bg=CARD)
        frame.pack(fill="both", expand=True, padx=10, pady=4)
        self.log_text = tk.Text(frame, wrap="none", font=("Consolas" if core.IS_WINDOWS else "DejaVu Sans Mono", 9),
                                relief="flat", bg="#fafafa")
        sb = ttk.Scrollbar(frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        ttk.Button(row, text="Refresh", command=self._load_log).pack(side="left")
        if core.IS_WINDOWS:
            ttk.Button(row, text="Open log folder", command=lambda: os.startfile(core.app_data_dir())).pack(
                side="left", padx=6)

    # ------------------------------------------------------- background work
    def run_bg(self, fn, done, *args):
        def worker():
            try:
                res = fn(*args)
                self.q.put(("done", done, res))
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
                    self.status_lbl.config(text=payload)
                elif kind == "error":
                    core.log.error("Error: %s", payload)
                    self._set_busy(False)
                    messagebox.showerror(core.APP_NAME, "Something went wrong:\n\n" + payload[-1500:])
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _set_busy(self, busy, text=""):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.quick_btn, self.clean_btn):
            b.configure(state=state)
        self.status_lbl.config(text=text)
        self.configure(cursor="watch" if busy else "")

    # ------------------------------------------------------------- scanning
    def scan(self, then=None):
        if self.busy:
            return
        self._set_busy(True, "Scanning… (this takes a few seconds)")

        def work():
            self.q.put(("progress", None, "Checking memory and CPU…"))
            ov = core.get_overview(0.5)
            self.q.put(("progress", None, "Looking at running programs…"))
            groups = core.scan_processes()
            self.q.put(("progress", None, "Measuring temporary files…"))
            junk = [core.scan_junk_target(t) for t in core.build_junk_targets()]
            startup = core.list_startup_items() if core.IS_WINDOWS else []
            return ov, groups, junk, startup

        def done(res):
            self.overview, self.groups, self.junk, self.startup = res
            keys = {g.key for g in self.groups if g.category != PROTECTED}
            self.sel_groups &= keys
            jkeys = {t.key for t in self.junk if not t.unavailable and t.size}
            self.sel_junk &= jkeys
            self._show_overview(self.overview)
            self._fill_programs()
            self._fill_junk()
            self._fill_memory()
            self._fill_startup()
            self._load_log()
            self._set_busy(False, "Last scan: " + time.strftime("%H:%M:%S"))
            self._update_summary()
            if then:
                then()

        self.run_bg(work, done)

    def _refresh_stats(self):
        if not self.busy:
            try:
                ov = core.get_overview(cpu_interval=None)
                self._show_overview(ov, verdicts=False)
            except Exception:
                pass
        self.after(3000, self._refresh_stats)

    def _show_overview(self, ov: core.Overview, verdicts=True):
        used = ov.ram_total - ov.ram_available
        self.card_ram.set(f"{ov.ram_used_pct:.0f}% used", ov.ram_used_pct,
                          f"{fmt_bytes(used)} of {fmt_bytes(ov.ram_total)}\n{fmt_bytes(ov.ram_available)} available",
                          level_color(ov.ram_used_pct))
        self.card_cpu.set(f"{ov.cpu_pct:.0f}%", ov.cpu_pct, f"{os.cpu_count()} logical cores\n ",
                          level_color(ov.cpu_pct, 60, 85))
        self.card_disk.set(f"{fmt_bytes(ov.disk_free)} free", ov.disk_used_pct,
                           f"{ov.disk_used_pct:.0f}% of {fmt_bytes(ov.disk_total)} used\n ",
                           level_color(ov.disk_used_pct, 80, 90))
        if ov.swap_total:
            self.card_swap.set(f"{ov.swap_pct:.0f}% used", ov.swap_pct,
                               f"{fmt_bytes(ov.swap_used)} of {fmt_bytes(ov.swap_total)}\n ",
                               level_color(ov.swap_pct, 60, 80))
        else:
            self.card_swap.set("off", 0, "No page file\n ", GOOD)
        if verdicts:
            for w in self.verdict.winfo_children():
                w.destroy()
            icons = {"ok": ("✔", GOOD), "warn": ("⚠", WARN), "bad": ("✖", BAD)}
            for level, text in ov.verdicts:
                icon, color = icons[level]
                row = tk.Frame(self.verdict, bg=CARD)
                row.pack(fill="x", padx=12, pady=3)
                tk.Label(row, text=icon, bg=CARD, fg=color, font=(FONT, 11, "bold")).pack(side="left")
                tk.Label(row, text=text, bg=CARD, fg=TEXT, font=(FONT, 10), justify="left",
                         wraplength=px(980)).pack(side="left", padx=6)

    # ---------------------------------------------------------- tab filling
    def _fill_programs(self):
        tv = self.tv_prog
        tv.delete(*tv.get_children())
        now = time.time()
        for g in self.groups:
            if g.category == PROTECTED and not self.show_protected_var.get():
                continue
            if g.memory < 1 * core.MB and g.cpu < 0.1 and g.category == PROTECTED:
                continue
            checked = g.key in self.sel_groups
            sel = LOCKED if g.category == PROTECTED else (CHECKED if checked else UNCHECKED)
            tags = []
            if g.category == PROTECTED:
                tags.append("protected")
            elif g.category == CAUTION:
                tags.append("caution")
            if checked:
                tags.append("checked")
            tv.insert("", "end", iid="p:" + g.key, tags=tags, values=(
                sel, g.display, g.count, fmt_bytes(g.memory), f"{g.cpu:.1f}%",
                fmt_duration(now - g.oldest_start), g.category, g.reason))

    def _toggle_program(self, event):
        tv = self.tv_prog
        iid = tv.identify_row(event.y) if event else tv.focus()
        if not iid:
            return
        if event and tv.identify_region(event.x, event.y) == "heading":
            return
        key = iid[2:]
        g = next((x for x in self.groups if x.key == key), None)
        if not g:
            return
        if g.category == PROTECTED:
            self.status_lbl.config(text=f"{g.display} is protected ({g.reason}).")
            return
        if key in self.sel_groups:
            self.sel_groups.discard(key)
        else:
            self.sel_groups.add(key)
        checked = key in self.sel_groups
        tags = [t for t in tv.item(iid, "tags") if t != "checked"] + (["checked"] if checked else [])
        tv.item(iid, tags=tags)
        tv.set(iid, "sel", CHECKED if checked else UNCHECKED)
        tv.focus(iid)
        self._update_summary()
        return "break"

    def _fill_junk(self):
        tv = self.tv_junk
        tv.delete(*tv.get_children())
        for t in self.junk:
            note = t.unavailable or (f"{t.skipped_recent} recent file(s) kept" if t.skipped_recent else "")
            note = (note + " — " if note else "") + t.description
            usable = not t.unavailable and t.size > 0
            checked = t.key in self.sel_junk
            tags = ([] if usable else ["off"]) + (["checked"] if checked else [])
            sel = (CHECKED if checked else UNCHECKED) if usable else "–"
            nfiles = str(len(t.files)) if t.special != "recyclebin" else ("-" if not t.files else "items")
            tv.insert("", "end", iid="j:" + t.key, tags=tags,
                      values=(sel, t.title, nfiles, fmt_bytes(t.size), note))

    def _toggle_junk(self, event):
        tv = self.tv_junk
        iid = tv.identify_row(event.y)
        if not iid or tv.identify_region(event.x, event.y) == "heading":
            return
        tv.focus(iid)
        tv.selection_set(iid)
        t = next((x for x in self.junk if x.key == iid[2:]), None)
        if not t:
            return
        self.junk_desc.config(text=t.description)
        if t.unavailable or not t.size:
            self.status_lbl.config(text=f"{t.title}: " + (t.unavailable or "nothing to clean"))
            return "break"
        if t.key in self.sel_junk:
            self.sel_junk.discard(t.key)
        else:
            self.sel_junk.add(t.key)
        checked = t.key in self.sel_junk
        tags = [x for x in tv.item(iid, "tags") if x != "checked"] + (["checked"] if checked else [])
        tv.item(iid, tags=tags)
        tv.set(iid, "sel", CHECKED if checked else UNCHECKED)
        self._update_summary()
        return "break"

    def view_junk_files(self):
        iid = self.tv_junk.focus()
        t = next((x for x in self.junk if "j:" + x.key == iid), None)
        if not t:
            messagebox.showinfo(core.APP_NAME, "Click a location in the list first.")
            return
        win = tk.Toplevel(self)
        win.title(f"Files in: {t.title}")
        win.geometry(f"{px(900)}x{px(520)}")
        win.configure(bg=CARD)
        shown = t.files[:2000]
        head = f"{len(t.files)} file(s), {fmt_bytes(t.size)} total. Biggest first"
        if len(t.files) > len(shown):
            head += f" (showing the first {len(shown)})"
        tk.Label(win, text=head + ".", bg=CARD, fg=TEXT, font=(FONT, 10)).pack(anchor="w", padx=10, pady=8)
        if t.roots:
            tk.Label(win, text="Folders: " + "; ".join(t.roots[:6]) + (" …" if len(t.roots) > 6 else ""),
                     bg=CARD, fg=MUTED, font=(FONT, 9), wraplength=px(860), justify="left").pack(anchor="w", padx=10)
        frame = tk.Frame(win, bg=CARD)
        frame.pack(fill="both", expand=True, padx=10, pady=8)
        tv = ttk.Treeview(frame, columns=("size", "path"), show="headings")
        tv.heading("size", text="Size")
        tv.heading("path", text="File")
        tv.column("size", width=px(90), anchor="e", stretch=False)
        tv.column("path", width=px(760), anchor="w")
        sb = ttk.Scrollbar(frame, command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for path, size in shown:
            tv.insert("", "end", values=(fmt_bytes(size), path))
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))

    def _fill_memory(self):
        ov = self.overview
        if ov is None:
            return
        if ov.standby is not None:
            self.mem_info.config(text=f"Standby cache right now: {fmt_bytes(ov.standby)}     "
                                      f"Completely empty RAM: {fmt_bytes(ov.ram_free)}")
        elif core.IS_WINDOWS:
            self.mem_info.config(text="Standby cache size: shown when running as admin "
                                      "(use 'Restart as admin' at the top).")
        else:
            self.mem_info.config(text="This feature is only available on Windows.")
        can = core.IS_WINDOWS and core.is_admin()
        self.purge_chk.configure(state="normal" if can else "disabled")
        if not can:
            self.purge_var.set(False)

    def _fill_startup(self):
        tv = self.tv_start
        tv.delete(*tv.get_children())
        if not core.IS_WINDOWS:
            tv.insert("", "end", values=("(Windows only)", "", "", ""))
            return
        for i, s in enumerate(self.startup):
            tv.insert("", "end", iid=f"s:{i}", tags=[] if s.enabled else ["off"],
                      values=(s.name, "Enabled" if s.enabled else "Disabled", s.source, s.command))

    def set_startup(self, enabled: bool):
        sel = self.tv_start.selection()
        if not sel:
            messagebox.showinfo(core.APP_NAME, "Select one or more startup apps in the list first.")
            return
        errors = []
        for iid in sel:
            if not iid.startswith("s:"):
                continue
            item = self.startup[int(iid[2:])]
            ok, msg = core.set_startup_enabled(item, enabled)
            if not ok:
                errors.append(f"{item.name}: {msg}")
        self._fill_startup()
        self._load_log()
        if errors:
            messagebox.showwarning(core.APP_NAME, "Some items could not be changed:\n\n" + "\n".join(errors))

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

    # -------------------------------------------------------------- summary
    def _selection(self):
        groups = [g for g in self.groups if g.key in self.sel_groups]
        junk = [t for t in self.junk if t.key in self.sel_junk]
        return groups, junk, bool(self.purge_var.get())

    def _update_summary(self):
        groups, junk, purge = self._selection()
        parts = []
        if groups:
            parts.append(f"{len(groups)} program(s) (~{fmt_bytes(sum(g.memory for g in groups))} RAM)")
        if junk:
            parts.append(f"{len(junk)} junk location(s) ({fmt_bytes(sum(t.size for t in junk))})")
        if purge:
            parts.append("standby memory cache")
        self.summary_lbl.config(text="Selected: " + ", ".join(parts) if parts else
                                "Nothing selected yet. Tick items in the tabs below, or try Quick Boost.")

    # ---------------------------------------------------------- quick boost
    def quick_boost(self):
        if self.busy:
            return

        def pick():
            self.sel_groups.clear()
            self.sel_junk = {t.key for t in self.junk if t.quick_boost and not t.unavailable and t.size > 0}
            self.purge_var.set(core.IS_WINDOWS and core.is_admin())
            self._fill_programs()
            self._fill_junk()
            self._update_summary()
            self.review(quick=True)

        self.scan(then=pick)

    def restart_admin(self):
        if core.relaunch_as_admin():
            self.destroy()

    # --------------------------------------------------------------- review
    def review(self, quick=False):
        groups, junk, purge = self._selection()
        if not (groups or junk or purge):
            if quick:
                messagebox.showinfo(core.APP_NAME, "Quick Boost found nothing safe to clear automatically.\n\n"
                                                   "Your best option is to close heavy programs on the Programs tab.")
            else:
                messagebox.showinfo(core.APP_NAME, "Nothing is selected yet.\n\nTick programs on the Programs tab "
                                                   "or locations on the Junk files tab, or click Quick Boost.")
            return

        win = tk.Toplevel(self)
        win.title("Review: this is exactly what will be cleared")
        win.geometry(f"{px(820)}x{px(600)}")
        win.configure(bg=CARD)
        win.transient(self)
        win.grab_set()
        tk.Label(win, text="Please review before anything happens", bg=CARD, fg=TEXT,
                 font=(FONT, 14, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(win, text="Nothing has been changed yet. Click 'Clean now' to go ahead, or Cancel.",
                 bg=CARD, fg=MUTED, font=(FONT, 10)).pack(anchor="w", padx=16)

        txt = tk.Text(win, wrap="word", font=(FONT, 10), relief="flat", bg="#fafafa", padx=12, pady=10)
        txt.tag_configure("h", font=(FONT, 11, "bold"), spacing1=8, spacing3=4)
        txt.tag_configure("warn", foreground=WARN)
        txt.tag_configure("muted", foreground=MUTED)
        txt.tag_configure("total", font=(FONT, 11, "bold"), foreground=ACCENT, spacing1=10)

        ram_est = 0
        if groups:
            txt.insert("end", f"Programs to close ({len(groups)})\n", "h")
            for g in groups:
                ram_est += g.memory
                txt.insert("end", f"  • {g.display}  —  {g.count} process(es), ~{fmt_bytes(g.memory)}\n")
                if g.category == CAUTION:
                    txt.insert("end", f"      ⚠ {g.reason}. Save your work in it first.\n", "warn")
            if self.force_var.get():
                txt.insert("end", "  Programs that don't close within 8 seconds will be FORCE-closed "
                                  "(unsaved work lost).\n", "warn")
            else:
                txt.insert("end", "  Programs are asked to close normally. If one asks 'Save changes?', "
                                  "answer it, or it stays open.\n", "muted")
        disk_est = 0
        if junk:
            txt.insert("end", "Files to delete\n", "h")
            for t in junk:
                disk_est += t.size
                count = "" if t.special == "recyclebin" else f"{len(t.files)} files, "
                txt.insert("end", f"  • {t.title}  —  {count}{fmt_bytes(t.size)}\n")
                biggest = [p for p, _ in t.files[:3]] if t.special != "recyclebin" else []
                for p in biggest:
                    txt.insert("end", f"        e.g. {p}\n", "muted")
            txt.insert("end", "  (Use 'View files' on the Junk files tab to see every file.) "
                              "Files in use are skipped.\n", "muted")
        if purge:
            txt.insert("end", "Memory cache\n", "h")
            sb = self.overview.standby if self.overview else None
            txt.insert("end", "  • Clear the Windows standby cache" +
                       (f" (~{fmt_bytes(sb)})" if sb else "") + "\n")
            txt.insert("end", "    This raises 'free' RAM; apps may reopen slightly slower for a while.\n", "muted")

        txt.insert("end", f"\nExpected: about {fmt_bytes(ram_est)} RAM and {fmt_bytes(disk_est)} disk space freed"
                   + (" (plus the standby cache)" if purge else "") + ".\n", "total")

        if quick and not groups:
            heavy = [g for g in self.groups if g.category != PROTECTED][:4]
            if heavy:
                txt.insert("end", "\nNot selected, but using the most memory right now:\n", "h")
                for g in heavy:
                    txt.insert("end", f"  • {g.display}  —  ~{fmt_bytes(g.memory)}\n")
                txt.insert("end", "Closing one of these will free far more RAM than cleaning. You can tick them "
                                  "on the Programs tab.\n", "muted")
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=16, pady=10)

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=16, pady=(0, 14))
        ttk.Button(btns, text="Cancel", command=win.destroy).pack(side="right")

        def go():
            win.destroy()
            self.clean(groups, junk, purge)

        ttk.Button(btns, text="Clean now", style="Accent.TButton", command=go).pack(side="right", padx=8)

    # ---------------------------------------------------------------- clean
    def clean(self, groups, junk, purge):
        force = bool(self.force_var.get())
        self._set_busy(True, "Cleaning…")
        core.log.info("=== Clean started: %d program(s), %d junk location(s), purge=%s, force=%s ===",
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
                self.q.put(("progress", None, "Clearing standby memory…"))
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
        win = tk.Toplevel(self)
        win.title("Done: before and after")
        win.geometry(f"{px(760)}x{px(560)}")
        win.configure(bg=CARD)
        win.transient(self)
        freed_disk = sum(r.get("freed", 0) for r in results["junk"])
        ram_gain = after.ram_available - before.ram_available
        headline = []
        if ram_gain > 50 * core.MB:
            headline.append(f"{fmt_bytes(ram_gain)} more RAM available")
        if freed_disk:
            headline.append(f"{fmt_bytes(freed_disk)} disk space freed")
        tk.Label(win, text="✔ " + (" · ".join(headline) if headline else "Done"), bg=CARD, fg=GOOD,
                 font=(FONT, 15, "bold")).pack(anchor="w", padx=16, pady=(14, 8))

        tbl = ttk.Treeview(win, columns=("what", "before", "after", "change"), show="headings", height=5)
        for c, t, w in (("what", "", 230), ("before", "Before", 140), ("after", "After", 140),
                        ("change", "Change", 140)):
            tbl.heading(c, text=t)
            tbl.column(c, width=px(w), anchor="w" if c == "what" else "e")

        def row(label, b, a, fmt):
            d = a - b
            sign = "+" if d > 0 else ""
            tbl.insert("", "end", values=(label, fmt(b), fmt(a), sign + fmt(d)))

        row("RAM available", before.ram_available, after.ram_available, fmt_bytes)
        row("RAM used", before.ram_used_pct, after.ram_used_pct, lambda v: f"{v:.0f}%")
        row("Completely empty RAM", before.ram_free, after.ram_free, fmt_bytes)
        row(f"Free space on {before.disk_path}", before.disk_free, after.disk_free, fmt_bytes)
        tbl.pack(fill="x", padx=16)

        txt = tk.Text(win, wrap="word", font=(FONT, 10), relief="flat", bg="#fafafa", padx=12, pady=10, height=12)
        txt.tag_configure("h", font=(FONT, 10, "bold"), spacing1=6)
        txt.tag_configure("warn", foreground=WARN)
        if results["programs"]:
            txt.insert("end", "Programs\n", "h")
            for r in results["programs"]:
                line = f"  • {r['name']}: "
                bits = []
                if r["closed"]:
                    bits.append(f"{r['closed']} closed")
                if r["forced"]:
                    bits.append(f"{r['forced']} force-closed")
                if r["still_running"]:
                    bits.append(f"{r['still_running']} still running")
                txt.insert("end", line + (", ".join(bits) or "already closed") + "\n",
                           "warn" if r["still_running"] else "")
                if r["still_running"]:
                    txt.insert("end", "      It may be waiting for you to save, or it's running as a background "
                                      "service. Check its window, or enable force-close.\n", "warn")
        if results["junk"]:
            txt.insert("end", "Files\n", "h")
            for r in results["junk"]:
                extra = f", {r['failed']} in use (skipped)" if r.get("failed") else ""
                if r.get("skipped"):
                    txt.insert("end", f"  • {r['title']}: skipped ({r['skipped']})\n", "warn")
                else:
                    txt.insert("end", f"  • {r['title']}: {r['deleted']} deleted, "
                                      f"{fmt_bytes(r['freed'])} freed{extra}\n")
        if results["purge"]:
            ok, msg = results["purge"]
            txt.insert("end", "Memory cache\n", "h")
            txt.insert("end", f"  • {msg}\n", "" if ok else "warn")
        txt.insert("end", "\nEverything above is also saved on the History tab.\n")
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=16, pady=10)
        ttk.Button(win, text="OK", style="Accent.TButton", command=win.destroy).pack(pady=(0, 14))


def main():
    try:
        app = App()
    except tk.TclError as e:
        print("Could not open a window:", e)
        sys.exit(1)
    app.mainloop()


if __name__ == "__main__":
    main()
