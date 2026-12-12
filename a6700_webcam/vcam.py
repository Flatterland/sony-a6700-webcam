"""Virtual webcam output with pyvirtualcam's interface.

On Windows it drives our own "Sony a6700 Webcam" camera (a renamed Softcam DLL, see driver.py) through ctypes.
Elsewhere, or if that camera isn't installed, it falls back to pyvirtualcam (OBS Virtual Camera on Windows and
macOS, v4l2loopback on Linux).

    with Camera(1280, 720, 30) as cam:
        cam.send(frame_bgr)            # numpy uint8 array, shape (720, 1280, 3), BGR
        cam.sleep_until_next_frame()
"""
from __future__ import annotations

import ctypes
import sys
import time

from . import driver


class VirtualCameraError(RuntimeError):
    pass


class _Softcam:
    def __init__(self, width, height, fps):
        if width % 4 or height % 4:
            raise VirtualCameraError("width and height must be multiples of 4")
        path = driver.sender_dll()
        if not path:
            raise VirtualCameraError("the 'Sony a6700 Webcam' camera is not installed")
        self.lib = ctypes.CDLL(path)
        self.lib.scCreateCamera.restype = ctypes.c_void_p
        self.lib.scCreateCamera.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_float]
        self.lib.scDeleteCamera.argtypes = [ctypes.c_void_p]
        self.lib.scSendFrame.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.lib.scIsConnected.argtypes = [ctypes.c_void_p]
        self.lib.scIsConnected.restype = ctypes.c_bool
        # Softcam advertises this frame rate to video apps and paces scSendFrame() to it by itself
        self.handle = self.lib.scCreateCamera(width, height, float(fps))
        self.paces_itself = True
        if not self.handle:
            raise VirtualCameraError("could not create the camera: is another copy of the app already running?")
        self.device = driver.CAMERA_NAME

    def send(self, frame):
        self.lib.scSendFrame(self.handle, frame.ctypes.data)

    def connected(self) -> bool:
        return bool(self.lib.scIsConnected(self.handle))

    def close(self):
        if self.handle:
            self.lib.scDeleteCamera(self.handle)
            self.handle = None


class _PyVirtualCam:
    def __init__(self, width, height, fps):
        import pyvirtualcam

        try:
            self.cam = pyvirtualcam.Camera(width=width, height=height, fps=fps, fmt=pyvirtualcam.PixelFormat.BGR)
        except RuntimeError as e:
            raise VirtualCameraError(str(e)) from e
        self.device = self.cam.device
        self.paces_itself = False

    def send(self, frame):
        self.cam.send(frame)

    def connected(self) -> bool:
        return True  # pyvirtualcam can't tell

    def close(self):
        self.cam.close()


class Camera:
    """backend: "auto" (our camera if installed, else pyvirtualcam), "softcam" or "pyvirtualcam"."""

    def __init__(self, width: int, height: int, fps: float = 30, backend: str = "auto"):
        import numpy as np

        self._np = np
        self.width, self.height, self.fps = width, height, fps
        if backend == "auto":
            backend = "softcam" if sys.platform == "win32" and driver.is_installed() else "pyvirtualcam"
        self.backend = backend
        self._impl = _Softcam(width, height, fps) if backend == "softcam" else _PyVirtualCam(width, height, fps)
        self.device = self._impl.device
        self._next = time.perf_counter()
        self.frames_sent = 0

    def send(self, frame) -> None:
        if frame.shape != (self.height, self.width, 3) or frame.dtype != self._np.uint8:
            raise ValueError("frame must be uint8 BGR of shape (%d, %d, 3)" % (self.height, self.width))
        self._impl.send(self._np.ascontiguousarray(frame))
        self.frames_sent += 1

    @property
    def in_use(self) -> bool:
        """True once a video app has opened the camera (Softcam only; always True with pyvirtualcam)."""
        return self._impl.connected()

    def sleep_until_next_frame(self) -> None:
        if self._impl.paces_itself:
            return  # send() already waited for the frame slot
        self._next += 1.0 / self.fps
        delay = self._next - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            self._next = time.perf_counter()  # running late: don't try to catch up

    def close(self) -> None:
        self._impl.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
