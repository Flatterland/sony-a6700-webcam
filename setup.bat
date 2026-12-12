@echo off
rem One-time setup: creates a private Python environment in .venv and installs the four packages it needs.
setlocal
cd /d "%~dp0"

rem Pick the newest Python 3.10+ (several versions may be installed, and "py -3" can point at an old one).
set "PY="
for %%V in (3.14 3.13 3.12 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo Python 3.10 or later is needed. Install it from https://www.python.org/downloads/
    echo ^(tick "Add python.exe to PATH"^), then run setup.bat again.
    pause & exit /b 1
)
echo Using Python: %PY%

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment in .venv ...
    %PY% -m venv .venv || (pause & exit /b 1)
)
echo Installing packages ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -e . || (pause & exit /b 1)

echo.
echo Installing the "Sony a6700 Webcam" camera in Windows (it asks for administrator permission once) ...
".venv\Scripts\python.exe" -m a6700_webcam install

echo.
".venv\Scripts\python.exe" -m a6700_webcam check
echo.
echo Setup finished. Double-click a6700-webcam.bat to open the app.
pause
