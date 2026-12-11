@echo off
rem Runs Exhale from source (if you'd rather not use Exhale.exe).
setlocal
cd /d "%~dp0"
title Exhale launcher

set "PY="
set "PYW="
where py >nul 2>nul && (set "PY=py -3" & set "PYW=pyw -3")
if not defined PY (
    where python >nul 2>nul && (set "PY=python" & set "PYW=pythonw")
)
if defined PY (
    %PY% -c "import sys" >nul 2>nul || set "PY="
)
if not defined PY (
    echo.
    echo  Python is not installed. Either use Exhale.exe, or install Python from
    echo  https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^)
    echo.
    pause
    exit /b 1
)

%PY% -c "import psutil, customtkinter" >nul 2>nul || (
    echo Installing the packages Exhale needs ^(psutil, customtkinter^)...
    %PY% -m pip install --user --disable-pip-version-check -r "%~dp0requirements.txt" || (
        echo Could not install the packages. Check your internet connection and try again.
        pause
        exit /b 1
    )
)

start "" %PYW% "%~dp0exhale.py"
exit /b 0
