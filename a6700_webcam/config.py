"""Per-user settings: this PC's identity towards the camera and the camera's saved Bluetooth/Wi-Fi details.

Stored in %APPDATA%\\a6700-webcam\\config.ini (override the folder with the A6700_WEBCAM_HOME environment variable).
"""
import configparser
import os
import socket
import uuid
from pathlib import Path


def home() -> Path:
    base = os.environ.get("A6700_WEBCAM_HOME") or os.path.join(os.environ.get("APPDATA") or Path.home(), "a6700-webcam")
    return Path(base)


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or home() / "config.ini"
        self.cp = configparser.ConfigParser(interpolation=None)  # passwords may contain '%'
        if self.path.exists():
            self.cp.read(self.path, encoding="utf-8")
        for s in ("identity", "camera", "settings"):
            if not self.cp.has_section(s):
                self.cp.add_section(s)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("; a6700-webcam settings (contains the camera's Wi-Fi password; keep private)\n")
            self.cp.write(f)

    # ---- identity: a stable random ID, like the phone app keeps one per install
    def identity(self) -> tuple[bytes, str]:
        ident = self.cp["identity"]
        if "guid" not in ident:
            ident["guid"] = str(uuid.uuid4()).upper()
            ident["name"] = (socket.gethostname() or "a6700-webcam")[:39]
            self.save()
        return uuid.UUID(ident["guid"]).bytes, ident.get("name", "a6700-webcam")

    # ---- camera details learned over Bluetooth
    def camera(self) -> dict:
        return dict(self.cp["camera"])

    def set_camera(self, **values) -> None:
        cam = self.cp["camera"]
        changed = False
        for k, v in values.items():
            if v is not None and cam.get(k) != str(v):
                cam[k] = str(v)
                changed = True
        if changed:
            self.save()

    # ---- user choices (connection mode, size, quality)
    def settings(self) -> dict:
        return dict(self.cp["settings"])

    def set_settings(self, **values) -> None:
        s = self.cp["settings"]
        changed = False
        for k, v in values.items():
            if v is not None and s.get(k) != str(v):
                s[k] = str(v)
                changed = True
        if changed:
            self.save()

    def unset_camera(self, *keys) -> None:
        cam = self.cp["camera"]
        if any(k in cam for k in keys):
            for k in keys:
                cam.pop(k, None)
            self.save()

    def forget_camera(self) -> None:
        self.cp["camera"].clear()
        self.save()
