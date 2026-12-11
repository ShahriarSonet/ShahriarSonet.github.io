"""
Exhale - core logic (no GUI code in this file).

Everything here only *looks* at the system unless a function name starts
with an action verb (close_, delete_, purge_, set_). The GUI always shows the
user a preview and asks for confirmation before calling any of those.

Built for Windows 10/11. It also imports on other systems (handy for testing),
where the Windows-only features simply report themselves as unavailable.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import glob
import logging
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

import psutil

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import winreg
    from ctypes import wintypes

APP_NAME = "Exhale"
GB = 1024 ** 3
MB = 1024 ** 2

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------


def app_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    path = os.path.join(base, "Exhale")
    os.makedirs(path, exist_ok=True)
    return path


LOG_PATH = os.path.join(app_data_dir(), "cleanup-log.txt")
log = logging.getLogger("slowpchelper")
if not log.handlers:
    log.setLevel(logging.INFO)
    _fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(_fh)


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------


def fmt_bytes(n: float) -> str:
    n = float(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit in ("B", "KB"):
                return f"{sign}{n:.0f} {unit}"
            return f"{sign}{n:.1f} {unit}"
        n /= 1024
    return f"{sign}{n:.1f} TB"


def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} h {minutes % 60} min"
    return f"{hours // 24} days"


# --------------------------------------------------------------------------
# Admin / Windows helpers
# --------------------------------------------------------------------------


def is_admin() -> bool:
    if IS_WINDOWS:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def relaunch_as_admin() -> bool:
    """Ask Windows (UAC prompt) to restart this program with admin rights."""
    if not IS_WINDOWS:
        return False
    exe = sys.executable
    if getattr(sys, "frozen", False):  # packaged .exe
        params = " ".join(f'"{a}"' for a in sys.argv[1:])
    else:
        if exe.lower().endswith("python.exe"):
            alt = exe[:-10] + "pythonw.exe"
            if os.path.exists(alt):
                exe = alt
        params = " ".join(f'"{a}"' for a in [os.path.abspath(sys.argv[0])] + sys.argv[1:])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
    return rc > 32


_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


# --------------------------------------------------------------------------
# System overview
# --------------------------------------------------------------------------


@dataclass
class Overview:
    ram_total: int
    ram_available: int
    ram_used_pct: float
    ram_free: int  # truly empty RAM (not even used as cache)
    swap_total: int
    swap_used: int
    swap_pct: float
    cpu_pct: float
    disk_path: str
    disk_total: int
    disk_free: int
    disk_used_pct: float
    standby: int | None = None  # Windows standby (cache) memory, if readable
    drives: list = field(default_factory=list)   # every drive, see list_drives()
    verdicts: list = field(default_factory=list)  # [(level, text)] level in ok/warn/bad


def system_drive() -> str:
    if IS_WINDOWS:
        return (os.environ.get("SystemDrive") or "C:") + "\\"
    return "/"


@dataclass
class Drive:
    path: str          # e.g. "D:\\"
    letter: str        # e.g. "D:"
    label: str         # volume name, e.g. "Data" (may be empty)
    kind: str          # "fixed" or "removable"
    total: int
    free: int
    used_pct: float
    is_system: bool


def _volume_label(path: str) -> str:
    if not IS_WINDOWS:
        return ""
    buf = ctypes.create_unicode_buffer(261)
    try:
        ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(path), buf, 261,
                                                          None, None, None, None, 0)
        return buf.value if ok else ""
    except Exception:
        return ""


def list_drives() -> list[Drive]:
    """All local drives (internal disks and USB drives). Skips CD/DVD and network drives."""
    sysdrive = os.path.normcase(system_drive())
    out, seen = [], set()
    try:
        parts = psutil.disk_partitions(all=False)
    except Exception:
        parts = []
    for p in parts:
        opts = (p.opts or "").lower()
        if "cdrom" in opts or "remote" in opts or not p.fstype:
            continue
        if not IS_WINDOWS and (p.mountpoint.startswith(("/proc", "/sys", "/dev", "/run", "/snap"))
                               or p.fstype in ("squashfs", "overlay", "tmpfs")):
            continue
        key = os.path.normcase(p.mountpoint)
        if key in seen:
            continue
        try:
            du = psutil.disk_usage(p.mountpoint)
        except (OSError, PermissionError):
            continue  # e.g. an empty card reader
        if du.total <= 0:
            continue
        seen.add(key)
        letter = p.mountpoint.rstrip("\\") if IS_WINDOWS else p.mountpoint
        out.append(Drive(path=p.mountpoint, letter=letter, label=_volume_label(p.mountpoint),
                         kind="removable" if "removable" in opts else "fixed", total=du.total, free=du.free,
                         used_pct=du.percent, is_system=key == sysdrive))
    if not any(d.is_system for d in out):  # always include the system drive
        du = psutil.disk_usage(system_drive())
        out.append(Drive(system_drive(), system_drive().rstrip("\\") or "/", _volume_label(system_drive()),
                         "fixed", du.total, du.free, du.percent, True))
    out.sort(key=lambda d: (not d.is_system, d.letter.lower()))
    return out


def get_overview(cpu_interval: float = 0.5) -> Overview:
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    cpu = psutil.cpu_percent(interval=cpu_interval)
    drive = system_drive()
    du = psutil.disk_usage(drive)
    ov = Overview(
        ram_total=vm.total,
        ram_available=vm.available,
        ram_used_pct=vm.percent,
        ram_free=getattr(vm, "free", vm.available),
        swap_total=sw.total,
        swap_used=sw.used,
        swap_pct=sw.percent,
        cpu_pct=cpu,
        disk_path=drive,
        disk_total=du.total,
        disk_free=du.free,
        disk_used_pct=du.percent,
    )
    ml = get_memory_lists()
    if ml:
        ov.standby = ml["standby"]
        ov.ram_free = ml["free"]
    ov.drives = list_drives()
    ov.verdicts = make_verdicts(ov)
    return ov


def make_verdicts(ov: Overview) -> list:
    v = []
    if ov.ram_used_pct >= 90:
        v.append(("bad", f"RAM is {ov.ram_used_pct:.0f}% full. This is very likely why your PC feels slow. "
                         "Close some heavy programs (see the Apps page)."))
    elif ov.ram_used_pct >= 75:
        v.append(("warn", f"RAM is {ov.ram_used_pct:.0f}% full, which is getting high. Closing a heavy program or two will help."))
    else:
        v.append(("ok", f"RAM is fine ({ov.ram_used_pct:.0f}% used, {fmt_bytes(ov.ram_available)} available)."))
    if ov.cpu_pct >= 85:
        v.append(("bad", f"CPU is very busy ({ov.cpu_pct:.0f}%). Look for programs with high CPU % on the Apps page."))
    elif ov.cpu_pct >= 60:
        v.append(("warn", f"CPU is fairly busy ({ov.cpu_pct:.0f}%)."))
    drives = ov.drives or [Drive(ov.disk_path, ov.disk_path.rstrip("\\"), "", "fixed", ov.disk_total,
                                 ov.disk_free, ov.disk_used_pct, True)]
    for d in drives:
        free_pct = 100 - d.used_pct
        if free_pct < 10:
            extra = (" Windows slows down when the system drive is nearly full. Clearing junk files will help."
                     if d.is_system else "")
            v.append(("bad", f"Drive {d.letter} is almost full ({fmt_bytes(d.free)} free).{extra}"))
        elif free_pct < 20 and d.is_system:
            v.append(("warn", f"Drive {d.letter} is getting full ({fmt_bytes(d.free)} free)."))
    if ov.swap_total and ov.swap_pct >= 80:
        v.append(("warn", f"The page file is {ov.swap_pct:.0f}% used, so Windows is using the disk as extra RAM, which is slow."))
    if all(level == "ok" for level, _ in v):
        v.append(("ok", "Nothing looks overloaded right now. If it still feels slow, check CPU % on the Apps page."))
    return v


# --------------------------------------------------------------------------
# Windows memory lists (standby cache) - read + purge. Needs admin.
# --------------------------------------------------------------------------

_SystemMemoryListInformation = 80
_MemoryPurgeStandbyList = 4

if IS_WINDOWS:
    class _SYSTEM_MEMORY_LIST_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("ZeroPageCount", ctypes.c_size_t),
            ("FreePageCount", ctypes.c_size_t),
            ("ModifiedPageCount", ctypes.c_size_t),
            ("ModifiedNoWritePageCount", ctypes.c_size_t),
            ("BadPageCount", ctypes.c_size_t),
            ("PageCountByPriority", ctypes.c_size_t * 8),
            ("RepurposedPagesByPriority", ctypes.c_size_t * 8),
            ("ModifiedPageCountPageFile", ctypes.c_size_t),
        ]

    class _LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class _LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]

    class _TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", _LUID_AND_ATTRIBUTES * 1)]


def _enable_privilege(name: str) -> bool:
    if not IS_WINDOWS:
        return False
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_LUID)]
    advapi32.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_TOKEN_PRIVILEGES),
                                               wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(token)):
        return False
    try:
        luid = _LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False
        tp = _TOKEN_PRIVILEGES(1, (_LUID_AND_ATTRIBUTES * 1)(_LUID_AND_ATTRIBUTES(luid, 0x2)))
        ctypes.set_last_error(0)
        advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
        return ctypes.get_last_error() == 0  # 1300 = not all privileges assigned
    finally:
        kernel32.CloseHandle(token)


def get_memory_lists() -> dict | None:
    """Return {'standby', 'free', 'modified'} in bytes, or None if unavailable."""
    if not IS_WINDOWS or not is_admin():
        return None
    try:
        _enable_privilege("SeProfileSingleProcessPrivilege")
        info = _SYSTEM_MEMORY_LIST_INFORMATION()
        status = ctypes.windll.ntdll.NtQuerySystemInformation(
            _SystemMemoryListInformation, ctypes.byref(info), ctypes.sizeof(info), None)
        if status != 0:
            return None
        page = 4096
        return {
            "standby": sum(info.PageCountByPriority) * page,
            "free": (info.FreePageCount + info.ZeroPageCount) * page,
            "modified": info.ModifiedPageCount * page,
        }
    except Exception:
        return None


def purge_standby_list() -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "Only available on Windows."
    if not is_admin():
        return False, "Needs administrator rights."
    if not _enable_privilege("SeProfileSingleProcessPrivilege"):
        return False, "Windows refused the required privilege."
    cmd = ctypes.c_int(_MemoryPurgeStandbyList)
    status = ctypes.windll.ntdll.NtSetSystemInformation(
        _SystemMemoryListInformation, ctypes.byref(cmd), ctypes.sizeof(cmd))
    if status == 0:
        return True, "Standby memory cleared."
    return False, f"Windows returned error 0x{status & 0xFFFFFFFF:08X}."


# --------------------------------------------------------------------------
# Processes
# --------------------------------------------------------------------------

SAFE, CAUTION, PROTECTED = "Safe to close", "Caution", "Protected"

# Never offered for closing: Windows itself, security, drivers.
PROTECTED_NAMES = {
    "system", "system idle process", "idle", "registry", "memory compression", "secure system",
    "smss", "csrss", "wininit", "winlogon", "services", "lsass", "lsaiso", "svchost", "dwm",
    "explorer", "fontdrvhost", "sihost", "ctfmon", "taskhostw", "runtimebroker", "searchhost",
    "searchindexer", "searchapp", "startmenuexperiencehost", "shellexperiencehost", "textinputhost",
    "audiodg", "spoolsv", "msmpeng", "nissrv", "mpdefendercoreservice", "securityhealthservice",
    "securityhealthsystray", "smartscreen", "conhost", "dllhost", "wudfhost", "lsm", "wmiprvse",
    "sgrmbroker", "applicationframehost", "dashost", "unsecapp", "taskmgr", "useroobebroker",
    "lockapp", "logonui", "userinit", "crashpad_handler", "werfault", "trustedinstaller",
    "tiworker", "msiexec", "setup", "nvdisplay.container", "nvcontainer", "igfxem", "igfxhk",
    "igfxtray", "igfxcuiservice", "rtkauduservice64", "rthdvcpl", "amdrsserv", "atiesrxx",
    "atieclxx", "intelcphdcpsvc", "jhi_service", "lms", "wlanext", "vmmem", "vmcompute",
    "systemd", "init", "kthreadd", "xorg", "xvfb", "dbus-daemon", "gnome-shell", "sshd",
}

# Programs where the user might lose unsaved work, or might be in a call.
CAUTION_NAMES = {
    "winword": "may have unsaved documents",
    "excel": "may have unsaved spreadsheets",
    "powerpnt": "may have unsaved presentations",
    "outlook": "may have an unsent email draft",
    "onenote": "notes usually autosave",
    "msaccess": "may have unsaved work",
    "notepad": "may have unsaved text",
    "notepad++": "may have unsaved text",
    "code": "may have unsaved code",
    "devenv": "may have unsaved code",
    "pycharm64": "may have unsaved code",
    "idea64": "may have unsaved code",
    "sublime_text": "may have unsaved text",
    "photoshop": "may have unsaved images",
    "illustrator": "may have unsaved work",
    "afterfx": "may have unsaved work",
    "adobe premiere pro": "may have unsaved work",
    "acad": "may have unsaved drawings",
    "blender": "may have unsaved work",
    "obs64": "may be recording or streaming",
    "teams": "you may be in a call",
    "ms-teams": "you may be in a call",
    "zoom": "you may be in a call",
    "skype": "you may be in a call",
    "chrome": "unsubmitted forms may be lost (tabs can be restored)",
    "msedge": "unsubmitted forms may be lost (tabs can be restored)",
    "firefox": "unsubmitted forms may be lost (tabs can be restored)",
    "brave": "unsubmitted forms may be lost (tabs can be restored)",
    "opera": "unsubmitted forms may be lost (tabs can be restored)",
    "msedgewebview2": "used inside other apps (Widgets, Teams, Office...)",
    "python": "may be running a script",
    "pythonw": "may be running a script",
    "java": "may be running an app or game server",
    "javaw": "may be running an app or game",
    "vmware-vmx": "a virtual machine is running",
    "virtualboxvm": "a virtual machine is running",
}

FRIENDLY_NAMES = {
    "chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Mozilla Firefox",
    "brave": "Brave Browser", "opera": "Opera", "msedgewebview2": "Edge WebView2",
    "winword": "Microsoft Word", "excel": "Microsoft Excel", "powerpnt": "Microsoft PowerPoint",
    "outlook": "Microsoft Outlook", "onenote": "Microsoft OneNote", "teams": "Microsoft Teams",
    "ms-teams": "Microsoft Teams", "code": "Visual Studio Code", "devenv": "Visual Studio",
    "discord": "Discord", "spotify": "Spotify", "steam": "Steam", "steamwebhelper": "Steam (web helper)",
    "epicgameslauncher": "Epic Games Launcher", "onedrive": "OneDrive", "dropbox": "Dropbox",
    "zoom": "Zoom", "slack": "Slack", "whatsapp": "WhatsApp", "telegram": "Telegram",
    "phoneexperiencehost": "Phone Link", "widgets": "Windows Widgets", "obs64": "OBS Studio",
    "notepad": "Notepad", "photoshop": "Adobe Photoshop", "acrobat": "Adobe Acrobat",
    "acrord32": "Adobe Acrobat Reader", "adobe desktop service": "Adobe Creative Cloud",
    "creative cloud": "Adobe Creative Cloud", "ccxprocess": "Adobe Creative Cloud helper",
    "googledrivefs": "Google Drive", "battle.net": "Battle.net", "eadesktop": "EA app",
    "upc": "Ubisoft Connect", "vlc": "VLC media player", "skype": "Skype",
}


def _base_name(name: str) -> str:
    n = (name or "").strip().lower()
    return n[:-4] if n.endswith(".exe") else n


def _current_user() -> str:
    try:
        return psutil.Process().username().lower()
    except Exception:
        return ""


def _own_pids() -> set:
    pids = {os.getpid()}
    try:
        for p in psutil.Process().parents():
            pids.add(p.pid)
    except Exception:
        pass
    return pids


@dataclass
class ProcGroup:
    key: str            # base name, e.g. "chrome"
    display: str        # friendly name
    pids: list
    memory: int         # sum of working sets (approximate: shared memory counts more than once)
    cpu: float          # % of whole machine (same scale as Task Manager)
    oldest_start: float
    category: str
    reason: str
    exe: str = ""

    @property
    def count(self):
        return len(self.pids)


def classify(base: str, owned_by_user: bool, own: bool) -> tuple[str, str]:
    if own:
        return PROTECTED, "this program (Exhale)"
    if base in PROTECTED_NAMES:
        return PROTECTED, "part of Windows or a driver"
    if not owned_by_user:
        return PROTECTED, "system or background service"
    if base in CAUTION_NAMES:
        return CAUTION, CAUTION_NAMES[base]
    return SAFE, "regular app; it will be asked to close normally"


def scan_processes(sample_seconds: float = 0.8) -> list[ProcGroup]:
    """Return running programs grouped by name, heaviest memory first."""
    me = _current_user()
    own = _own_pids()
    procs = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            p.cpu_percent(None)  # prime the CPU counter
            procs.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(sample_seconds)
    ncpu = psutil.cpu_count() or 1
    groups: dict[str, ProcGroup] = {}
    rank = {SAFE: 0, CAUTION: 1, PROTECTED: 2}
    for p in procs:
        try:
            with p.oneshot():
                pid = p.pid
                name = p.info["name"] or ""
                if pid in (0, 4) and not name:
                    name = "System"
                base = _base_name(name)
                if not base:
                    continue
                try:
                    mem = p.memory_info().rss
                except (psutil.AccessDenied, OSError):
                    mem = 0
                try:
                    cpu = p.cpu_percent(None) / ncpu
                except (psutil.AccessDenied, OSError):
                    cpu = 0.0
                try:
                    started = p.create_time()
                except (psutil.AccessDenied, OSError):
                    started = time.time()
                try:
                    user = (p.username() or "").lower()
                except (psutil.AccessDenied, OSError):
                    user = ""
                try:
                    exe = p.exe()
                except (psutil.AccessDenied, OSError):
                    exe = ""
        except psutil.NoSuchProcess:
            continue
        owned = bool(me) and user == me and pid not in (0, 4)
        cat, reason = classify(base, owned, pid in own)
        g = groups.get(base)
        if g is None:
            g = ProcGroup(key=base, display=FRIENDLY_NAMES.get(base, name), pids=[], memory=0, cpu=0.0,
                          oldest_start=started, category=cat, reason=reason, exe=exe)
            groups[base] = g
        g.pids.append(pid)
        g.memory += mem
        g.cpu += cpu
        g.oldest_start = min(g.oldest_start, started)
        if not g.exe and exe:
            g.exe = exe
        if rank[cat] > rank[g.category]:  # one protected member protects the whole group
            g.category, g.reason = cat, reason
    return sorted(groups.values(), key=lambda g: g.memory, reverse=True)


def close_group(group: ProcGroup, force_if_needed: bool, wait_seconds: float = 8.0) -> dict:
    """Ask every process in the group to close, like clicking the X button.

    Only if force_if_needed is True and they are still running after
    wait_seconds are they force-closed (that loses unsaved work).
    """
    result = {"name": group.display, "closed": 0, "forced": 0, "still_running": 0, "errors": []}
    if group.category == PROTECTED:
        result["errors"].append("protected; skipped")
        return result
    alive = []
    for pid in group.pids:
        try:
            p = psutil.Process(pid)
            if _base_name(p.name()) != group.key:  # PID was reused by something else
                continue
            alive.append(p)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied as e:
            result["errors"].append(str(e))
    if not alive:
        return result
    if IS_WINDOWS:
        # taskkill without /F sends a normal "please close" message to the windows.
        args = ["taskkill"]
        for p in alive:
            args += ["/PID", str(p.pid)]
        subprocess.run(args, capture_output=True, creationflags=_NO_WINDOW)
    else:
        for p in alive:
            try:
                p.terminate()
            except psutil.Error:
                pass
    gone, alive = psutil.wait_procs(alive, timeout=wait_seconds)
    result["closed"] = len(gone)
    if alive and force_if_needed:
        for p in alive:
            try:
                p.kill()
            except psutil.Error as e:
                result["errors"].append(str(e))
        gone2, alive = psutil.wait_procs(alive, timeout=3)
        result["forced"] = len(gone2)
    result["still_running"] = len(alive)
    log.info("Close %s: closed=%d forced=%d still_running=%d", group.display, result["closed"],
             result["forced"], result["still_running"])
    return result


def is_running(*names: str) -> bool:
    wanted = {_base_name(n) for n in names}
    for p in psutil.process_iter(["name"]):
        if _base_name(p.info["name"] or "") in wanted:
            return True
    return False


# --------------------------------------------------------------------------
# Junk files
# --------------------------------------------------------------------------


@dataclass
class JunkTarget:
    key: str
    title: str
    description: str
    roots: list                 # folders whose *contents* may be deleted (the folders themselves stay)
    min_age_minutes: int = 60   # skip files changed recently (they may be in use)
    needs_admin: bool = False
    blocked_by: tuple = ()      # process names that must not be running
    quick_boost: bool = True    # included in Quick Boost
    special: str = ""           # "recyclebin"
    # filled by scan:
    files: list = field(default_factory=list)   # [(path, size)]
    size: int = 0
    skipped_recent: int = 0
    unavailable: str = ""       # reason it can't be cleaned right now


def _env(name, default=""):
    return os.environ.get(name, default)


def build_junk_targets() -> list[JunkTarget]:
    t: list[JunkTarget] = []
    if IS_WINDOWS:
        local = _env("LOCALAPPDATA")
        windir = _env("SystemRoot", r"C:\Windows")
        progdata = _env("ProgramData", r"C:\ProgramData")
        t.append(JunkTarget("user_temp", "Your temporary files",
                            "Leftovers from installers and apps (%TEMP%). Files touched in the last hour are kept.",
                            [_env("TEMP") or tempfile.gettempdir()]))
        t.append(JunkTarget("win_temp", "Windows temporary files",
                            r"Leftovers in C:\Windows\Temp. Files touched in the last hour are kept.",
                            [os.path.join(windir, "Temp")], needs_admin=True))
        t.append(JunkTarget("wer", "Windows error reports",
                            "Old crash reports kept by Windows Error Reporting.",
                            [os.path.join(progdata, r"Microsoft\Windows\WER\ReportArchive"),
                             os.path.join(progdata, r"Microsoft\Windows\WER\ReportQueue"),
                             os.path.join(local, r"Microsoft\Windows\WER\ReportArchive"),
                             os.path.join(local, r"Microsoft\Windows\WER\ReportQueue")],
                            min_age_minutes=0, needs_admin=True))
        t.append(JunkTarget("d3d", "DirectX shader cache",
                            "Graphics cache. Rebuilt automatically, so games may load a bit slower the first time.",
                            [os.path.join(local, "D3DSCache")], min_age_minutes=0))
        browser_parts = ("Cache", "Code Cache", "GPUCache")
        for key, title, base, procs in (
            ("chrome", "Google Chrome cache", r"Google\Chrome\User Data", ("chrome",)),
            ("edge", "Microsoft Edge cache", r"Microsoft\Edge\User Data", ("msedge",)),
            ("brave", "Brave cache", r"BraveSoftware\Brave-Browser\User Data", ("brave",)),
        ):
            root = os.path.join(local, base)
            if not os.path.isdir(root):
                continue
            roots = []
            for profile in glob.glob(os.path.join(root, "*")):
                for part in browser_parts:
                    p = os.path.join(profile, part)
                    if os.path.isdir(p):
                        roots.append(p)
            t.append(JunkTarget(key, title,
                                "Cached web pages and images. Logins, history and bookmarks are NOT touched. "
                                "The browser must be closed.",
                                roots, min_age_minutes=0, blocked_by=procs, quick_boost=False))
        ff = os.path.join(local, r"Mozilla\Firefox\Profiles")
        if os.path.isdir(ff):
            t.append(JunkTarget("firefox", "Firefox cache",
                                "Cached web pages and images. Logins, history and bookmarks are NOT touched. "
                                "Firefox must be closed.",
                                glob.glob(os.path.join(ff, "*", "cache2")), min_age_minutes=0,
                                blocked_by=("firefox",), quick_boost=False))
        t.append(JunkTarget("recyclebin", "Recycle Bin",
                            "Files you deleted earlier. Emptying it is permanent, so check it first if unsure.",
                            [], min_age_minutes=0, quick_boost=False, special="recyclebin"))
    else:
        t.append(JunkTarget("user_temp", "Temporary files",
                            "Temporary files (demo mode, not on Windows).",
                            [tempfile.gettempdir()]))
    return t


def _is_link(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        if hasattr(entry, "is_junction") and entry.is_junction():
            return True
    except OSError:
        return True
    return False


def _walk_files(root: str):
    """Yield (path, size, mtime) for files under root, never following links/junctions."""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if _is_link(e):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            yield e.path, st.st_size, st.st_mtime
                    except OSError:
                        continue
        except OSError:
            continue


def scan_junk_target(t: JunkTarget) -> JunkTarget:
    t.files, t.size, t.skipped_recent, t.unavailable = [], 0, 0, ""
    if t.special == "recyclebin":
        size, count = recycle_bin_info()
        t.size = size
        t.files = [("(items in the Recycle Bin)", size)] if count else []
        if count:
            t.description = f"{count} deleted item(s). Emptying it is permanent, so check it first if unsure."
        return t
    if t.needs_admin and not is_admin():
        t.unavailable = "needs admin (use 'Restart as admin')"
    if t.blocked_by and is_running(*t.blocked_by):
        t.unavailable = f"close {FRIENDLY_NAMES.get(t.blocked_by[0], t.blocked_by[0])} first"
    cutoff = time.time() - t.min_age_minutes * 60
    for root in t.roots:
        if not os.path.isdir(root):
            continue
        for path, size, mtime in _walk_files(root):
            if t.min_age_minutes and mtime > cutoff:
                t.skipped_recent += 1
                continue
            t.files.append((path, size))
            t.size += size
    t.files.sort(key=lambda x: x[1], reverse=True)
    return t


def _inside(path: str, root: str) -> bool:
    try:
        rp, rr = os.path.realpath(path), os.path.realpath(root)
        return os.path.commonpath([rp, rr]) == rr and rp != rr
    except ValueError:
        return False


def delete_junk_target(t: JunkTarget) -> dict:
    """Delete exactly the files found by the last scan (re-checking each one)."""
    res = {"title": t.title, "deleted": 0, "freed": 0, "failed": 0}
    if t.special == "recyclebin":
        ok = empty_recycle_bin()
        if ok:
            res["deleted"], res["freed"] = len(t.files), t.size
        else:
            res["failed"] = 1
        log.info("Recycle Bin emptied: %s (%s)", ok, fmt_bytes(t.size))
        return res
    if t.unavailable:
        res["skipped"] = t.unavailable
        return res
    cutoff = time.time() - t.min_age_minutes * 60
    for path, _ in t.files:
        if not any(_inside(path, r) for r in t.roots):  # safety net: never leave the target folders
            res["failed"] += 1
            continue
        try:
            st = os.lstat(path)
            if t.min_age_minutes and st.st_mtime > cutoff:
                continue
            os.remove(path)
            res["deleted"] += 1
            res["freed"] += st.st_size
        except FileNotFoundError:
            pass
        except OSError:
            res["failed"] += 1  # usually "file in use" - perfectly normal
    # remove now-empty sub-folders (never the root folders themselves)
    for root in t.roots:
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            if os.path.realpath(dirpath) == os.path.realpath(root):
                continue
            if os.path.islink(dirpath):
                continue
            try:
                os.rmdir(dirpath)  # only succeeds when empty
            except OSError:
                pass
    log.info("Junk %s: deleted %d files, freed %s, %d in use/failed", t.title, res["deleted"],
             fmt_bytes(res["freed"]), res["failed"])
    return res


if IS_WINDOWS:
    class _SHQUERYRBINFO(ctypes.Structure):
        if ctypes.sizeof(ctypes.c_void_p) == 4:  # shellapi.h packs this struct on 32-bit Windows
            _pack_ = 1
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


def recycle_bin_info() -> tuple[int, int]:
    if not IS_WINDOWS:
        return 0, 0
    info = _SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
        return int(info.i64Size), int(info.i64NumItems)
    return 0, 0


def empty_recycle_bin() -> bool:
    if not IS_WINDOWS:
        return False
    flags = 0x1 | 0x2 | 0x4  # no confirmation, no progress UI, no sound
    rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    return rc == 0 or (rc & 0xFFFFFFFF) == 0x8000FFFF  # E_UNEXPECTED = already empty


# --------------------------------------------------------------------------
# Startup apps (same on/off switch that Task Manager uses - fully reversible)
# --------------------------------------------------------------------------

_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


@dataclass
class StartupItem:
    name: str
    command: str
    source: str
    enabled: bool
    hive: object
    approved_key: str
    needs_admin: bool
    reg_name: str = ""  # value name in the approved key (file name for startup-folder items)


def _startup_sources():
    if not IS_WINDOWS:
        return []
    hkcu, hklm = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    run = r"Software\Microsoft\Windows\CurrentVersion\Run"
    return [
        ("registry", hkcu, run, 0, "Current user", _APPROVED + r"\Run", False),
        ("registry", hklm, run, winreg.KEY_WOW64_64KEY, "All users", _APPROVED + r"\Run", True),
        ("registry", hklm, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", winreg.KEY_WOW64_64KEY,
         "All users (32-bit)", _APPROVED + r"\Run32", True),
        ("folder", hkcu, os.path.join(_env("APPDATA"), r"Microsoft\Windows\Start Menu\Programs\Startup"), 0,
         "Startup folder (you)", _APPROVED + r"\StartupFolder", False),
        ("folder", hklm, os.path.join(_env("ProgramData"), r"Microsoft\Windows\Start Menu\Programs\StartUp"), 0,
         "Startup folder (all users)", _APPROVED + r"\StartupFolder", True),
    ]


def _approved_state(hive, key, name) -> bool:
    try:
        with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            data, _ = winreg.QueryValueEx(k, name)
            return not (bytes(data)[0] & 1)  # odd first byte = disabled
    except OSError:
        return True


def list_startup_items() -> list[StartupItem]:
    items = []
    for kind, hive, path, flags, label, approved, admin in _startup_sources():
        if kind == "registry":
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | flags) as k:
                    i = 0
                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        i += 1
                        items.append(StartupItem(name, str(value), label, _approved_state(hive, approved, name),
                                                 hive, approved, admin))
            except OSError:
                continue
        else:
            if not os.path.isdir(path):
                continue
            for fn in os.listdir(path):
                if fn.lower() == "desktop.ini":
                    continue
                items.append(StartupItem(os.path.splitext(fn)[0], os.path.join(path, fn), label,
                                         _approved_state(hive, approved, fn), hive, approved, admin, reg_name=fn))
    return sorted(items, key=lambda s: s.name.lower())


def set_startup_enabled(item: StartupItem, enabled: bool) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "Only available on Windows."
    if item.needs_admin and not is_admin():
        return False, "This one applies to all users. Use 'Restart as admin' first."
    name = item.reg_name or item.name
    if enabled:
        data = bytes([2] + [0] * 11)
    else:
        ft = int((time.time() + 11644473600) * 10_000_000)  # FILETIME of now, like Task Manager writes
        data = bytes([3, 0, 0, 0]) + ft.to_bytes(8, "little")
    try:
        with winreg.CreateKeyEx(item.hive, item.approved_key, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)
    except OSError as e:
        return False, str(e)
    item.enabled = enabled
    log.info("Startup item %r %s", item.name, "enabled" if enabled else "disabled")
    return True, "ok"


def now_str() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
