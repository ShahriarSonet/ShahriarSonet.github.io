# Exhale (Windows 11)

Give your PC room to breathe. Exhale is a retro monochrome-and-red app
(dot-matrix numbers, dotted gauges, true black) for when your PC feels slow or
laggy. It shows **what** is slowing your PC down and, only after you review a
full list and click **Clean now**, clears exactly what you selected.

## How to start it

**Easiest:** download `Exhale.exe` and double-click it. It's a single file:
no install, and no Python needed. Pin it to the taskbar or put it on your
desktop.

Windows SmartScreen may warn about it the first time, because it's a new app
that isn't code-signed. Click **More info → Run anyway**.

**From source (optional):** with Python installed, double-click
`Start Exhale.bat`, or run `build_exe.bat` to build `dist\Exhale.exe` yourself.

**Admin mode:** some extras (Windows temp files, error reports and the memory
standby cache) need administrator rights. Click **Restart as admin** in the
sidebar when you want them. Everything else works without admin.

## What it does

| Page | What you see | What it can do (only after you confirm) |
|---|---|---|
| **Home** | Dotted ring gauges for RAM, CPU, the Windows drive and the page file (they turn red when high), a plain-English verdict, **every drive** (C:, D:, USB drives…) with free space, the apps using the most memory, and the **Quick Boost** button | — |
| **Apps** | Running programs, heaviest first: memory, CPU, how long each has been running, and a status (Safe / Careful / Protected) | Close the apps you tick |
| **Junk files** | Temp files, browser caches, error reports, DirectX shader cache and the Recycle Bin (all drives), with sizes. **View** lists every file. | Delete the locations you tick |
| **Memory** | How much RAM Windows is using as standby cache (admin) | Clear the standby cache |
| **Startup** | Apps that launch when you sign in, each with an on/off switch | Turn them off or on (the same switch Task Manager uses, so it's fully reversible) |
| **History** | A log of everything the app has done | — |

**Quick Boost** rescans and pre-selects only the safe items (temp files, the
shader cache, and the standby cache when running as admin). It still shows you
the review screen first, and it suggests the heaviest apps you might want to
close. After cleaning, a **before/after** screen shows what was freed.

## Safety rules built in

- **Nothing happens without a review screen.** It lists every app to close and
  every location to delete, with example files.
- **Windows itself is protected.** System processes, security software,
  drivers, other users' and system services, and Exhale itself can't be selected.
- **Apps are closed politely.** Each one gets a normal "please close" message,
  so it can ask *Save changes?*. Force-closing only happens if you turn that
  switch on. Apps marked **Careful** (Word, Excel, browsers, Teams, Zoom and so
  on) carry a warning about unsaved work or calls.
- **Only known junk folders are touched.** Deletion is limited to the folders
  shown. Every file is re-checked to be inside them, and shortcuts/junctions
  are never followed.
- **Files changed in the last hour are kept** in temp folders, because they may
  still be in use. Files that are open are skipped automatically.
- **Browser caches** are only cleaned when that browser is closed. Logins,
  history, passwords and bookmarks are never touched.
- **The Recycle Bin** is never part of Quick Boost. You have to tick it yourself.
- Everything is logged to `%LOCALAPPDATA%\Exhale\cleanup-log.txt`.

## An honest note about "freeing RAM"

Windows deliberately fills spare RAM with a cache of recently used files, and
hands that memory back instantly when a program needs it. So a high "used"
number doesn't automatically mean a slow PC, and wiping the cache doesn't make
it faster (apps may reopen a little slower for a while).

**The real speed-up comes from closing apps that hog memory or CPU**, which is
why the Apps page matters most. Junk cleanup mainly helps when a drive is
nearly full.

## How Exhale.exe is built

`.github/workflows/build-exhale.yml` builds the .exe on a Windows machine in
GitHub Actions on every change. Before building, it runs
`tools/windows_smoke_test.py`, which tests the Windows-only features on a real
Windows machine: drives, protected processes, gentle and forced closing, junk
deletion safety (including junctions), the startup switch and the memory
cache. It then starts the finished .exe to check it opens and completes a scan.

## Files

- `exhale.py`: the window (customtkinter, monochrome + red theme)
- `core.py`: scanning and cleaning logic
- `dotmatrix.py`: the dot-matrix lettering, dotted ring gauges and dotted bars (drawn in code, no font files)
- `make_icon.py`, `exhale.ico`: the app icon
- `Start Exhale.bat`, `build_exe.bat`: run from source / build the .exe yourself
- `tools/windows_smoke_test.py`: automated Windows checks used by the build
