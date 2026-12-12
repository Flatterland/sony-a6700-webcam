@echo off
rem Removes the "Sony a6700 Webcam" camera from Windows (asks for administrator permission).
rem Afterwards you can delete this folder; settings live in %APPDATA%\a6700-webcam.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m a6700_webcam uninstall
pause
