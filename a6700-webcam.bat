@echo off
rem Double-click: opens the a6700 Webcam window.
rem With arguments it runs the command line instead, e.g.  a6700-webcam.bat run --link router   or   a6700-webcam.bat check
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo First run: setting up ...
    call setup.bat || exit /b 1
)
if "%~1"=="" (
    start "" ".venv\Scripts\pythonw.exe" -m a6700_webcam ui
    exit /b 0
)
".venv\Scripts\python.exe" -m a6700_webcam %*
if errorlevel 1 pause
