@echo off
rem Optional: build a single SlowPCHelper.exe you can pin to the taskbar.
rem Needs Python installed. The result is in the "dist" folder.
setlocal
cd /d "%~dp0"
py -3 -m pip install --user --disable-pip-version-check -r requirements.txt pyinstaller || goto :fail
py -3 -m PyInstaller --noconfirm --onefile --windowed --collect-data customtkinter --name SlowPCHelper slow_pc_helper.py || goto :fail
echo.
echo Done: %~dp0dist\SlowPCHelper.exe
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
