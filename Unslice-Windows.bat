@echo off
REM Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
REM Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
rem Double-click to start Twoo STEP CAD Toolbox with the Unslice plug-in loaded from this folder.
rem Nothing is copied into the toolbox: it is pointed at this folder's plugins\ with TOSTEP_PLUGIN_PATH.
setlocal
cd /d "%~dp0"
set "HERE=%~dp0"
if "%HERE:~-1%"=="\" set "HERE=%HERE:~0,-1%"
set "SAVED=%HERE%\toolbox-path.txt"
set "TB="
if exist "%SAVED%" set /p TB=<"%SAVED%"
call :check
if defined OK goto found
if defined TWOO_STEP_DIR set "TB=%TWOO_STEP_DIR%"
call :check
if defined OK goto found
for /d %%D in ("%HERE%\..\Twoo-STEP-CAD-Toolbox*" "%HERE%\..\twoo-step-cad-toolbox*" "%HERE%\..\Twoo STEP CAD Toolbox*" "%USERPROFILE%\Desktop\Twoo-STEP-CAD-Toolbox*" "%USERPROFILE%\Downloads\Twoo-STEP-CAD-Toolbox*" "%USERPROFILE%\Downloads\twoo-step-cad-toolbox*") do (
  if exist "%%~fD\run_tostep.py" set "TB=%%~fD"
)
call :check
if defined OK goto found
:ask
echo Unslice is a plug-in for Twoo STEP CAD Toolbox, and the toolbox folder was not found.
echo Drag the Twoo STEP CAD Toolbox folder into this window (or type its path), then press Enter.
set "TB="
set /p TB=^> 
set "TB=%TB:"=%"
call :check
if defined OK goto found
echo That folder has no run_tostep.py in it. Try again, or close this window to stop.
goto ask
:found
> "%SAVED%" echo %TB%
echo Twoo STEP CAD Toolbox: %TB%
echo Unslice plug-in:       %HERE%\plugins\unslice  (look for the "G-code to STEP" tab)
if defined TOSTEP_PLUGIN_PATH (set "TOSTEP_PLUGIN_PATH=%HERE%\plugins;%TOSTEP_PLUGIN_PATH%") else (set "TOSTEP_PLUGIN_PATH=%HERE%\plugins")
call "%TB%\Twoo STEP CAD Toolbox (Windows).bat" %*
exit /b %errorlevel%

:check
set "OK="
if not defined TB exit /b 0
if exist "%TB%\run_tostep.py" if exist "%TB%\Twoo STEP CAD Toolbox (Windows).bat" set "OK=1"
exit /b 0
