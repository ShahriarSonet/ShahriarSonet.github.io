# Slow PC Helper (Windows 11)

A small windowed app for when your PC feels slow or laggy. It shows **what** is
slowing your PC down and, only after you review a full list and click
**Clean now**, clears exactly what you selected.

## How to start it

1. Install Python if you don't have it: <https://www.python.org/downloads/>.
   On the first installer screen, tick **"Add python.exe to PATH"**.
   (Or open Terminal and run `winget install Python.Python.3.12`.)
2. Download this `slow-pc-helper` folder.
3. Double-click **`Start Slow PC Helper.bat`**.
   The first time, it installs the one package it needs (`psutil`), then opens the app.

**Desktop shortcut:** right-click `Start Slow PC Helper.bat`, then choose
**Show more options → Send to → Desktop (create shortcut)**.

**Optional .exe:** double-click `build_exe.bat` to build `dist\SlowPCHelper.exe`,
which you can pin to the taskbar.

**Admin mode:** some extras (Windows temp files, error reports and the memory
standby cache) need administrator rights. Click **Restart as admin** at the top
of the app when you want them. Everything else works without admin.

## What it does

| Tab | What you see | What it can do (only after you confirm) |
|---|---|---|
| **Programs** | Every running program, heaviest first: memory, CPU, number of processes, how long it's been running, and a status | Close the programs you tick |
| **Junk files** | Temp files, browser caches, error reports, DirectX shader cache, Recycle Bin, with file counts and sizes. **View files** lists every file. | Delete the locations you tick |
| **Memory cache** | How much RAM Windows is using as standby cache (admin) | Clear the standby cache |
| **Startup apps** | Apps that launch when you sign in | Turn them off or on (the same switch Task Manager uses, so it's fully reversible) |
| **History** | A log of everything the app has done | — |

At the top, four cards show RAM, CPU, disk and page file use, updated every few
seconds, with a plain-English verdict such as *"RAM is 92% full. This is very
likely why your PC feels slow."*

**Quick Boost** rescans and pre-selects only the safe items (temp files, the
shader cache, and the standby cache when running as admin). It still shows you
the review screen first, and it suggests the heaviest programs you might want
to close.

After cleaning, a **before/after** screen shows how much RAM and disk space
was freed.

## Safety rules built in

- **Nothing happens without a review screen.** It lists every program to close
  and every location to delete, with the biggest example files.
- **Windows itself is protected.** System processes, security software,
  drivers, other users' and system services, and this app can't be selected.
- **Programs are closed politely.** Each one gets a normal "please close"
  message, so it can ask *Save changes?*. Force-closing only happens if you
  tick that option. Orange rows (Word, Excel, browsers, Teams, Zoom and so on)
  carry a warning about unsaved work or calls.
- **Only known junk folders are touched.** Deletion is limited to the folders
  shown. Every file is re-checked to be inside them, and shortcuts/junctions
  are never followed.
- **Files changed in the last hour are kept** in temp folders, because they may
  still be in use. Files that are open are skipped automatically.
- **Browser caches** are only cleaned when that browser is closed. Logins,
  history, passwords and bookmarks are never touched.
- **The Recycle Bin** is never part of Quick Boost. You have to tick it yourself.
- Everything is logged to `%LOCALAPPDATA%\SlowPCHelper\cleanup-log.txt`.

## An honest note about "freeing RAM"

Windows deliberately fills spare RAM with a cache of recently used files, and
hands that memory back instantly when a program needs it. So a high "used"
number doesn't automatically mean a slow PC, and wiping the cache doesn't make
it faster (apps may reopen a little slower for a while).

**The real speed-up comes from closing programs that hog memory or CPU**, which
is why the Programs tab comes first. Junk cleanup mainly helps when your C:
drive is nearly full.

## Files

- `slow_pc_helper.py`: the window (tkinter, included with Python)
- `core.py`: scanning and cleaning logic
- `Start Slow PC Helper.bat`: one-click launcher
- `build_exe.bat`: optional .exe builder (PyInstaller)
