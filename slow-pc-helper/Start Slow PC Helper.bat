@echo off
setlocal
cd /d "%~dp0"
title Slow PC Helper launcher

rem --- find Python -------------------------------------------------------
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
    echo  Python is not installed on this PC.
    echo.
    echo  Install it from https://www.python.org/downloads/
    echo  ^(on the first installer screen, tick "Add python.exe to PATH"^)
    echo  or open Terminal and run:   winget install Python.Python.3.12
    echo.
    echo  Then double-click this file again.
    pause
    exit /b 1
)

rem --- check tkinter (the window toolkit, included with python.org Python) -
%PY% -c "import tkinter" >nul 2>nul || (
    echo Your Python is missing "tcl/tk and IDLE". Re-run the Python installer, choose Modify, and tick it.
    pause
    exit /b 1
)

rem --- install the two packages once ----------------------------------
%PY% -c "import psutil, customtkinter" >nul 2>nul || (
    echo Installing the packages this app needs ^(psutil, customtkinter^)...
    %PY% -m pip install --user --disable-pip-version-check -r "%~dp0requirements.txt" || (
        echo Could not install the packages. Check your internet connection and try again.
        pause
        exit /b 1
    )
)

rem --- start the app without a console window ---------------------------
start "" %PYW% "%~dp0slow_pc_helper.py"
exit /b 0
