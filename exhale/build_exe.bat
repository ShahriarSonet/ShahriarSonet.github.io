@echo off
rem Build Exhale.exe yourself (needs Python). The result is in the "dist" folder.
setlocal
cd /d "%~dp0"
py -3 -m pip install --user --disable-pip-version-check -r requirements.txt pyinstaller pillow || goto :fail
py -3 make_icon.py || goto :fail
py -3 -m PyInstaller --noconfirm --onefile --windowed --name Exhale --icon exhale.ico --add-data "exhale.ico;." --collect-data customtkinter exhale.py || goto :fail
echo.
echo Done: %~dp0dist\Exhale.exe
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
