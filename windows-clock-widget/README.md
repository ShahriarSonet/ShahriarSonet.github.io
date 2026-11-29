# Windows 11 Clock + Calendar Widget

A small Windows 11-style desktop widget that shows a large clock, today's date, and a month calendar. It uses only PowerShell and WPF, which come with Windows, so there's nothing to install.

## Features
- Follows your Windows light/dark mode and accent color (today is highlighted in your accent color)
- Drag it anywhere, and it remembers where you put it
- Change months with the arrows or the mouse wheel. Click the month title to jump back to today.
- Right-click menu: 24-hour clock, show seconds, always on top, start with Windows, reset position, exit
- Uses your regional settings for the first day of the week and for day and month names
- Runs only one copy at a time

## Setup
1. Download this folder, keeping `ClockWidget.ps1` and `Start Clock Widget.vbs` together, to a permanent place such as `Documents\ClockWidget`.
2. If you downloaded it as a zip, right-click `ClockWidget.ps1`, choose **Properties**, and tick **Unblock**.
3. Double-click **`Start Clock Widget.vbs`**.
4. To launch it automatically at sign-in, right-click the widget and choose **Start with Windows**.

Settings are stored in `%APPDATA%\Win11ClockWidget\settings.json`.

## Troubleshooting
- **Nothing happens when you double-click the .vbs file:** newer Windows builds can turn VBScript off. Run the widget directly instead:
  `powershell -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\path\to\ClockWidget.ps1"`
- **Win + D hides the widget:** turn on **Always on top**, or click the desktop again.
