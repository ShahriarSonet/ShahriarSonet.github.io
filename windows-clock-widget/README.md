# Windows 11 Clock + Calendar Widgets

Four separate Windows 11-style desktop widgets, built with PowerShell and WPF, which come with Windows. There's nothing to install.

| Widget | Start it with | What it shows |
|---|---|---|
| **Clock** | `Start Clock.vbs` | Large time and full date |
| **Analog clock** | `Start Analog Clock.vbs` | Round clock face with hands, numbers and the date. Right-click to change the size (Small to Extra large), switch between a smooth and a ticking second hand, or hide the second hand, numbers or date. |
| **Calendar** | `Start Calendar.vbs` | Month calendar with your events. Days with events have a dot; click a day to see its events. |
| **System monitor** | `Start System Monitor.vbs` | Live graphs of CPU, memory, GPU and network use, plus space used on each internal drive. Right-click to choose what to show, change the update speed (every 1, 2 or 5 seconds), or open Task Manager. |

All the widgets follow your light/dark mode and accent color. You can drag any of them anywhere, and each remembers where you put it. Right-click a widget for its options.

## Appearance
Right-click any widget to change how it looks:
- **Background:** Solid, 90% (the default), 75%, 50%, 25%, or **Clear (text only)**. With Clear, the text gets a soft shadow so it stays readable on your wallpaper.
- **Theme:** **Match Windows** (the default), **Dark** or **Light**. With Match Windows, a widget switches as soon as you change Windows between light and dark mode or pick a new accent color. You don't need to restart it. If you use the Clear background, choose the theme that suits your wallpaper: Dark gives white text and Light gives dark text.

## Setup
1. Copy this folder to a permanent place, such as `Documents\Widgets`.
2. If you downloaded it as a zip, right-click each `.ps1` file, choose **Properties**, and tick **Unblock**.
3. Double-click the `.vbs` file for each widget you want, such as `Start Analog Clock.vbs` and `Start Calendar.vbs`.
4. To launch a widget automatically at sign-in, right-click it and choose **Start with Windows**.

## Getting events from your school (Microsoft 365) account
The calendar widget can get events in two ways. You can use either one or both: right-click the calendar and open **Calendar sources**.

### Option A: classic Outlook desktop app (recommended)
If the **classic** Outlook app on your PC is signed in to your school account, the widget reads your events from it. This is on by default, and it doesn't need any approval from your school's IT.

- It reads the main calendar of every account in Outlook.
- Outlook doesn't need to be open. The widget starts it in the background when it needs to.
- The **new Outlook** app (the one with the "New Outlook" toggle) can't share events with other programs. If you only have the new Outlook, either switch back to classic Outlook or use Option B.

### Option B: a calendar link (ICS)
1. Go to [outlook.office.com](https://outlook.office.com) and sign in with your school account.
2. Open **Settings** (the gear icon), then **Calendar**, then **Shared calendars**.
3. Under **Publish a calendar**, choose your calendar and **Can view all details**, then click **Publish**.
4. Copy the **ICS** link.
5. Right-click the calendar widget, open **Calendar sources**, choose **Add calendar link**, and paste the link.

If there's no **Publish a calendar** section, your school has turned publishing off, so use Option A instead. Calendar links from Google Calendar and other services work too.

Events refresh every 10 minutes. To update them sooner, right-click the widget and choose **Refresh now**.

## Settings
Settings are stored in `%APPDATA%\Win11ClockWidget\` (`clock.json`, `analog.json`, `calendar.json` and `sysmon.json`). To change how often events refresh, edit `RefreshMinutes` in `calendar.json`.

## Troubleshooting
- **Nothing happens when you double-click a .vbs file:** newer Windows builds can turn VBScript off. Run the widget directly instead:
  `powershell -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\path\to\CalendarWidget.ps1"`
- **The line at the bottom of the calendar shows an Outlook error:** make sure classic Outlook opens and shows your school calendar. If Outlook is running as administrator, close it and open it normally.
- **The calendar link shows only "Busy":** publish it again with **Can view all details**.
- **Win + D hides the widgets:** turn on **Always on top** in the right-click menu.
