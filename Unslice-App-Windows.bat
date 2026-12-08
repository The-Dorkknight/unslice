@echo off
REM Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
REM Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
rem Double-click to start Unslice ON ITS OWN, in your web browser. (Unslice-Windows.bat starts it inside
rem Twoo STEP CAD Toolbox instead.) With the toolbox folder next to this one, its STEP engine is used.
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (py -3 "%~dp0app\start.py" %* & goto end)
where python >nul 2>nul && (python "%~dp0app\start.py" %* & goto end)
echo Unslice needs Python 3.9 or newer, and none was found.
echo Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then double-click this again.
:end
echo.
pause
