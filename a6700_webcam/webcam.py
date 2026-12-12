"""The webcam engine shared by the command line and the window: camera live view in, virtual webcam out."""
from __future__ import annotations

import threading
import time

from .camera import LiveView, _log
from .config import Config
from .vcam import Camera

SIZES = ("1280x720", "1024x576", "1920x1080")


def fit(img, w, h):
    """Scale to w x h keeping the aspect ratio, with black bars if needed."""
    import cv2
    import numpy as np

    ih, iw = img.shape[:2]
    if (iw, ih) == (w, h):
        return img
    s = min(w / iw, h / ih)
    nw, nh = max(1, round(iw * s)), max(1, round(ih * s))
    scaled = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    if (nw, nh) == (w, h):
        return scaled
    out = np.zeros((h, w, 3), np.uint8)
    x, y = (w - nw) // 2, (h - nh) // 2
    out[y:y + nh, x:x + nw] = scaled
    return out


def placeholder(w, h, text):
    import cv2
    import numpy as np

    img = np.full((h, w, 3), 24, np.uint8)
    k = w / 1280
    cv2.putText(img, "Sony a6700", (int(60 * k), h // 2 - int(30 * k)), cv2.FONT_HERSHEY_SIMPLEX, 1.6 * k, (220, 220, 220),
                max(1, int(3 * k)), cv2.LINE_AA)
    cv2.putText(img, text[:80], (int(60 * k), h // 2 + int(30 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.8 * k, (160, 160, 160),
                max(1, int(2 * k)), cv2.LINE_AA)
    return img


class Webcam:
    """Runs live view -> virtual webcam in a background thread.

    Read `state` ("stopped", "waiting", "live", "error"), `status` (text), `fps`, `in_use`, `device`,
    and `preview` (the newest output frame) from any thread.
    """

    def __init__(self, link="direct", size="1280x720", quality="high", fps=30, model="ILCE-6700",
                 wifi_interface=None, ip=None, backend="auto", config=None, log=_log):
        self.w, self.h = (int(x) for x in size.lower().split("x"))
        self.fps_out = fps
        self.backend = backend
        self.log = log
        self.cfg = config or Config()
        self.lv = LiveView(link=link, model=model, quality=quality, wifi_interface=wifi_interface, ip=ip,
                           config=self.cfg, log=log)
        self.cam: Camera | None = None
        self.state, self.status, self.device = "stopped", "Stopped", ""
        self.preview = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def fps(self) -> float:
        return self.lv.fps

    @property
    def hint(self) -> str:
        return "" if self.state == "live" else self.lv.hint

    @property
    def in_use(self) -> bool:
        try:
            return bool(self.cam and self.cam.in_use)
        except Exception:
            return False

    def open_output(self) -> None:
        """Create the virtual webcam (raises VirtualCameraError if none is available)."""
        self.cam = Camera(self.w, self.h, self.fps_out, backend=self.backend)
        self.device = self.cam.device
        self.log("Webcam: '%s' %dx%d at %d fps (%s)" % (self.device, self.w, self.h, self.fps_out, self.cam.backend))

    def start(self) -> None:
        if self.cam is None:
            self.open_output()
        self._stop.clear()
        self.lv.start()
        self.state = "waiting"
        self._thread = threading.Thread(target=self._run, name="a6700-webcam", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            f = self.lv.latest()
            if f is None:
                self.state, self.status = "waiting", self.lv.status
                out = placeholder(self.w, self.h, self.lv.status)
            else:
                self.state = "live"
                self.status = "Live"
                out = fit(f, self.w, self.h)
            self.preview = out
            try:
                self.cam.send(out)
                self.cam.sleep_until_next_frame()
            except Exception as e:
                self.state, self.status = "error", "The virtual webcam stopped working. Try Stop, then Start."
                self.log("Virtual webcam error: %s" % e)
                time.sleep(1)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        self.lv.close()
        if self.cam:
            self.cam.close()
            self.cam = None
        self.state, self.status, self.preview = "stopped", "Stopped", None
