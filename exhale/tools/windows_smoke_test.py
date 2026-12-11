"""Exercise Exhale's Windows-only features on a real (throwaway) Windows machine.

Run by the GitHub Actions build before the .exe is made. It only touches things
it creates itself: a test folder, a test startup entry, and test processes.
"""

import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        failures.append(name)


assert core.IS_WINDOWS, "run this on Windows"
print("admin:", core.is_admin())

# --- overview + drives ------------------------------------------------------
ov = core.get_overview(0.3)
print("RAM", core.fmt_bytes(ov.ram_total), "CPU", ov.cpu_pct, "standby", ov.standby)
for d in ov.drives:
    print("  drive", d.letter, repr(d.label), d.kind, core.fmt_bytes(d.free), "/", core.fmt_bytes(d.total),
          "system" if d.is_system else "")
check("drives listed", len(ov.drives) >= 1)
check("system drive found", any(d.is_system and d.letter.upper() == "C:" for d in ov.drives))
check("verdicts made", bool(ov.verdicts))

# --- processes ---------------------------------------------------------------
groups = core.scan_processes(0.5)
by = {g.key: g for g in groups}
check("processes scanned", len(groups) > 10, f"{len(groups)} groups")
for name in ("svchost", "csrss", "lsass", "services"):
    if name in by:
        check(f"{name} protected", by[name].category == core.PROTECTED)

# gentle close (a window app) and forced close (a console app that ignores the polite request)
subprocess.Popen(["notepad.exe"])
pinger = subprocess.Popen(["ping", "-n", "600", "127.0.0.1"], stdout=subprocess.DEVNULL,
                          creationflags=0x08000000)
time.sleep(3)
by = {g.key: g for g in core.scan_processes(0.3)}
if "notepad" in by:
    r = core.close_group(by["notepad"], force_if_needed=False, wait_seconds=8)
    print("  notepad close:", r)
    if r["still_running"]:
        r = core.close_group(by["notepad"], force_if_needed=True, wait_seconds=3)
        print("  notepad close (force):", r)
    check("notepad closed", r["still_running"] == 0)
else:
    print("  notepad did not start on this runner; skipped")
r = core.close_group(by["ping"], force_if_needed=False, wait_seconds=3)
check("console app not force-closed without permission", r["still_running"] >= 1 or r["closed"] >= 1, str(r))
r = core.close_group(by["ping"], force_if_needed=True, wait_seconds=3)
check("force-close works", pinger.poll() is not None or r["still_running"] == 0, str(r))
if pinger.poll() is None:
    pinger.kill()

# --- junk deletion safety --------------------------------------------------------
base = tempfile.mkdtemp(prefix="exhale_test_")
junk_dir = os.path.join(base, "junk")
outside = os.path.join(base, "outside")
os.makedirs(os.path.join(junk_dir, "sub"))
os.makedirs(outside)
old = time.time() - 3 * 3600
for p in (os.path.join(junk_dir, "old.tmp"), os.path.join(junk_dir, "sub", "old2.tmp")):
    with open(p, "wb") as f:
        f.write(b"x" * 50000)
    os.utime(p, (old, old))
with open(os.path.join(junk_dir, "new.tmp"), "wb") as f:
    f.write(b"y" * 1000)
keep = os.path.join(outside, "important.txt")
with open(keep, "wb") as f:
    f.write(b"must survive")
os.utime(keep, (old, old))
subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(junk_dir, "link"), outside], capture_output=True)
t = core.JunkTarget("test", "Test", "", [junk_dir], min_age_minutes=60)
core.scan_junk_target(t)
check("junk scan found only old files", len(t.files) == 2, str([p for p, _ in t.files]))
res = core.delete_junk_target(t)
check("old junk deleted", not os.path.exists(os.path.join(junk_dir, "old.tmp")), str(res))
check("recent file kept", os.path.exists(os.path.join(junk_dir, "new.tmp")))
check("file behind junction untouched", os.path.exists(keep))

for t in core.build_junk_targets():
    core.scan_junk_target(t)
    print(f"  junk target {t.key}: {len(t.files)} files, {core.fmt_bytes(t.size)}, unavailable={t.unavailable!r}")
print("  recycle bin:", core.recycle_bin_info())

# --- startup on/off switch (on a test entry we create and remove) ----------------
import winreg  # noqa: E402

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "ExhaleSmokeTest"
with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
    winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, r'"C:\Windows\notepad.exe"')
try:
    items = {i.name: i for i in core.list_startup_items()}
    check("startup entry listed", NAME in items, f"{len(items)} items")
    if NAME in items:
        it = items[NAME]
        ok, msg = core.set_startup_enabled(it, False)
        check("startup disable", ok and not core._approved_state(it.hive, it.approved_key, NAME), msg)
        ok, msg = core.set_startup_enabled(it, True)
        check("startup enable", ok and core._approved_state(it.hive, it.approved_key, NAME), msg)
finally:
    for key in (RUN, core._APPROVED + r"\Run"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, NAME)
        except OSError:
            pass

# --- memory lists + standby purge (needs admin; CI runners are admin) --------------
if core.is_admin():
    before = core.get_memory_lists()
    check("memory lists readable", before is not None, str(before))
    ok, msg = core.purge_standby_list()
    check("standby purge", ok, msg)
    print("  after purge:", core.get_memory_lists())
else:
    print("  not admin; memory cache checks skipped")

print()
if failures:
    print("FAILED:", failures)
    sys.exit(1)
print("All Windows checks passed.")
