"""Install / remove the "Sony a6700 Webcam" virtual camera (our renamed Softcam DirectShow filter) on Windows.

Installing copies the two DLLs to C:\\Program Files\\a6700-webcam and registers them, which needs one
administrator (UAC) prompt. Windows stores the DLL's path, so the app folder itself can move afterwards.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

CLSID = "{6A700CA4-1B2E-4F3D-9E5A-7C0A6700BEEF}"
CAMERA_NAME = "Sony a6700 Webcam"
DLL_NAME = "a6700_webcam_cam.dll"
BIN = Path(__file__).resolve().parent / "bin"
INSTALL_DIR = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", r"C:\Program Files")) / "a6700-webcam"


def _registered_path(view_64: bool) -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    access = winreg.KEY_READ | (winreg.KEY_WOW64_64KEY if view_64 else winreg.KEY_WOW64_32KEY)
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"CLSID\%s\InprocServer32" % CLSID, 0, access) as k:
            path = winreg.QueryValueEx(k, None)[0]
    except OSError:
        return None
    return path if os.path.exists(path) else None


def sender_dll() -> str | None:
    """Path of the installed DLL matching this Python's bitness (the sender must use the same build)."""
    return _registered_path(view_64=sys.maxsize > 2**32)


def is_installed() -> bool:
    return sender_dll() is not None


def _run_elevated(script: str) -> int:
    """Run a .cmd script as administrator (shows the UAC prompt) and wait for it. Returns its exit code."""
    fd, path = tempfile.mkstemp(suffix=".cmd")
    with os.fdopen(fd, "w", encoding="ascii", errors="replace") as f:
        f.write("@echo off\r\n" + script.replace("\n", "\r\n") + "\r\n")
    try:
        ps = ("$p = Start-Process -FilePath cmd.exe -ArgumentList '/c \"\"%s\"\"' -Verb RunAs -Wait -PassThru "
              "-WindowStyle Hidden; exit $p.ExitCode" % path)
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode
    finally:
        os.remove(path)


def install() -> bool:
    """Copy the DLLs to Program Files and register them (one UAC prompt). True on success."""
    for arch in ("x64", "x86"):
        if not (BIN / arch / DLL_NAME).exists():
            raise FileNotFoundError("missing %s; run native\\build_softcam.ps1" % (BIN / arch / DLL_NAME))
    d = INSTALL_DIR
    script = "\n".join([
        'mkdir "%s\\x64" 2>nul' % d, 'mkdir "%s\\x86" 2>nul' % d,
        'copy /y "%s" "%s\\x64\\" >nul || exit /b 2' % (BIN / "x64" / DLL_NAME, d),
        'copy /y "%s" "%s\\x86\\" >nul || exit /b 2' % (BIN / "x86" / DLL_NAME, d),
        'copy /y "%s" "%s\\" >nul' % (BIN / "SOFTCAM_LICENSE.txt", d),
        '"%%SystemRoot%%\\System32\\regsvr32.exe" /s "%s\\x64\\%s" || exit /b 3' % (d, DLL_NAME),
        '"%%SystemRoot%%\\SysWOW64\\regsvr32.exe" /s "%s\\x86\\%s" || exit /b 4' % (d, DLL_NAME),
    ])
    return _run_elevated(script) == 0 and is_installed()


def uninstall() -> bool:
    """Unregister the camera and delete its folder in Program Files (one UAC prompt)."""
    d = INSTALL_DIR
    script = "\n".join([
        'if exist "%s\\x64\\%s" "%%SystemRoot%%\\System32\\regsvr32.exe" /s /u "%s\\x64\\%s"' % (d, DLL_NAME, d, DLL_NAME),
        'if exist "%s\\x86\\%s" "%%SystemRoot%%\\SysWOW64\\regsvr32.exe" /s /u "%s\\x86\\%s"' % (d, DLL_NAME, d, DLL_NAME),
        'rmdir /s /q "%s" 2>nul' % d,
        "exit /b 0",
    ])
    return _run_elevated(script) == 0 and not is_installed()
