"""High-level live-view source: gets the camera onto Wi-Fi, keeps a PTP/IP session open, and hands out frames.

    from a6700_webcam import LiveView

    with LiveView() as lv:              # wakes the camera over Bluetooth, joins its Wi-Fi, connects
        for jpeg in lv.jpegs():          # newest live-view JPEG each time (1024x576 on the a6700)
            ...

Or run it in the background and poll the newest decoded frame: `lv.start(); lv.latest()`.
"""
from __future__ import annotations

import re
import threading
import time

from . import ble, discover, wifi
from .ble import CameraNotFound
from .config import Config
from .ptpip import LIVEVIEW_HIGH, LIVEVIEW_LOW, PTPIP_PORT, CameraRefused, PtpIpCamera, PtpIpError

CAMERA_IP = "192.168.122.1"  # the camera's address on its own Wi-Fi Direct network
CAMERA_SSID = re.compile(r"^DIRECT-[^:]*:ILCE-")  # Sony cameras' own Wi-Fi Direct networks


def _log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


DIRECT_HINT = "On the camera open MENU > Network > Cnct./PC Remote > Smartphone Connection. Close Sony's phone app."
ROUTER_HINT = ("Turn the camera on with PC Remote on, on the same Wi-Fi as this PC. "
               "First time: choose Pairing on the camera.")
PAIR_HINT = "If the camera asks whether to pair with this PC, choose OK."
REFUSED_HINT = {"direct": "Another app is using the camera. Close Sony's phone app, then reopen Smartphone Connection.",
                "router": "The camera hasn't accepted this PC. On the camera choose PC Remote Function > Pairing, "
                          "then choose OK when it asks."}


class LiveView:
    """Connection to one Sony camera.

    link:           "direct" = camera's own Wi-Fi (Ctrl w/ Smartphone; woken over Bluetooth)
                    "router" = camera and PC on the same router (camera in PC Remote, Wi-Fi Access Point mode)
    model:          Bluetooth name to look for in direct mode (ILCE-6700 for the a6700)
    quality:        "high" (1024x576) or "low" (640x360)
    wifi_interface: Windows Wi-Fi adapter for direct mode; None = the first one
    ip:             skip discovery and connect straight to this address
    """

    def __init__(self, link="direct", model="ILCE-6700", quality="high", wifi_interface=None, ip=None, config=None,
                 log=_log, port=PTPIP_PORT):
        if link not in ("direct", "router"):
            raise ValueError("link must be 'direct' or 'router'")
        self.link, self.model, self.quality, self.ip, self.log, self.port = link, model, quality, ip, log, port
        self.cfg = config or Config()
        self.wifi_interface = wifi_interface
        self.cam: PtpIpCamera | None = None
        self.status = "Starting..."  # plain-language, shown to users
        self.hint = ""                # what the user should do now, if anything
        self.fps = 0.0
        self._joined_wifi = False
        self._said_waiting = self._said_refused = False
        self._frame = None
        self._frame_time = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- connection
    def _reach_camera(self) -> str:
        if self.ip:
            return self.ip
        if self.link == "router":
            return self._find_on_network()
        if not self.wifi_interface:
            self.wifi_interface = wifi.default_interface()
        saved = self.cfg.camera()
        if saved.get("ssid") and wifi.connected_ssid(self.wifi_interface) == saved["ssid"]:
            return CAMERA_IP
        self.status = "Looking for your camera..."
        cw = ble.wake_camera_wifi(saved.get("ble_address") or None, self.model, log=self.log)
        self.cfg.set_camera(ble_address=cw.address, ssid=cw.ssid, password=cw.password)
        if self._stop.is_set():
            raise CameraNotFound("Stopped")
        self.status, self.hint = "Connecting to the camera's Wi-Fi...", ""
        wifi.join(cw.ssid, cw.password, self.wifi_interface, log=self.log)
        self._joined_wifi = True
        if self._stop.is_set():  # Stop was pressed while joining: don't leave the PC on the camera's network
            self._leave_camera_wifi()
            raise CameraNotFound("Stopped")
        return CAMERA_IP

    # ---- the camera's own Wi-Fi network (direct mode only)
    def _on_camera_wifi(self, interface) -> bool:
        ssid = wifi.connected_ssid(interface)
        return bool(ssid) and (ssid == self.cfg.camera().get("ssid") or bool(CAMERA_SSID.match(ssid)))

    def _leave_camera_wifi(self, wait: float = 5.0) -> None:
        """Take the PC off the camera's Wi-Fi (whoever joined it), so Windows goes back to the usual network."""
        try:
            iface = self.wifi_interface or wifi.default_interface()
            if self._joined_wifi or self._on_camera_wifi(iface):
                wifi.disconnect(iface)
                end = time.time() + wait
                while time.time() < end and self._on_camera_wifi(iface):
                    time.sleep(0.25)
        except Exception as e:  # no Wi-Fi adapter, netsh unavailable...
            self.log("Wi-Fi: couldn't check the camera's network (%s)" % e)
        self._joined_wifi = False

    def _find_on_network(self) -> str:
        # The camera's own Wi-Fi is not "your network": if the PC is still on it (say, after direct mode), leave it,
        # and never connect to or remember the camera's direct-mode address in router mode.
        try:
            iface = self.wifi_interface or wifi.default_interface()
            if self._on_camera_wifi(iface):
                self.log("Wi-Fi: leaving the camera's own network (router mode uses your usual network)")
                self._leave_camera_wifi()
        except Exception:
            pass  # no Wi-Fi adapter: the PC can't be on the camera's network
        saved = self.cfg.camera().get("router_ip")
        if saved == CAMERA_IP:
            self.cfg.unset_camera("router_ip")
            saved = None
        if saved and discover.port_open(saved, timeout=1.0):
            return saved
        self.status = "Looking for your camera on the network..."
        cams = [(ip, name) for ip, name in discover.find_cameras(self.log) if ip != CAMERA_IP]
        if not cams:
            raise CameraNotFound("Waiting for the camera on your network")
        ip, name = cams[0]
        self.log("Network: found %s at %s" % (name, ip))
        self.cfg.set_camera(router_ip=ip)
        return ip

    def connect(self) -> None:
        ip = self._reach_camera()
        guid, name = self.cfg.identity()
        self.status = "Connecting to the camera..."
        self.hint = PAIR_HINT if self.link == "router" else ""
        self.log("Camera: connecting to %s as '%s'%s" % (ip, name, " (accept the pairing on the camera if it asks)"
                                                         if self.link == "router" else ""))
        cam = PtpIpCamera(ip, guid, name, port=self.port)
        try:
            cam.connect(accept_wait=60 if self.link == "router" else 30)
        except BaseException:
            cam.close()
            raise
        cam.set_liveview_quality(LIVEVIEW_HIGH if self.quality == "high" else LIVEVIEW_LOW)
        self.cam = cam
        self._said_waiting = self._said_refused = False
        self.status, self.hint = "Live", ""
        self.log("Camera: connected, live view %s quality" % self.quality)

    def close(self, leave_wifi=True) -> None:
        self.stop()
        if self.cam:
            self.cam.close()
            self.cam = None
        if leave_wifi and self.link == "direct" and not self.ip:
            self._leave_camera_wifi()  # Windows then goes back to the usual network

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- frames
    def jpegs(self):
        """Yield live-view JPEGs as fast as the camera produces them (about 18-24 fps at high quality)."""
        misses = 0
        while not self._stop.is_set():
            jpg = self.cam.liveview_jpeg()
            if jpg is None:
                misses += 1
                if misses > 300:
                    raise PtpIpError("no live-view frames for 3 seconds")
                time.sleep(0.01)
                continue
            misses = 0
            yield jpg

    # ---- background mode with automatic reconnection
    def start(self) -> None:
        """Run in a background thread that reconnects on its own; read frames with latest()."""
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="a6700-liveview", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t, self._thread = self._thread, None
        if t and t is not threading.current_thread():
            t.join(timeout=5)

    def latest(self, max_age: float = 2.0):
        """Newest decoded frame (BGR numpy array) or None if nothing arrived within max_age seconds."""
        if self._frame is None or time.time() - self._frame_time > max_age:
            return None
        return self._frame

    def _run(self):
        import cv2
        import numpy as np

        while not self._stop.is_set():
            try:
                self.connect()
                n, t0 = 0, time.time()
                for jpg in self.jpegs():
                    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    if img is None:
                        continue
                    self._frame, self._frame_time = img, time.time()
                    n += 1
                    if time.time() - t0 >= 10:
                        self.fps = n / (time.time() - t0)
                        self.log("Camera: %dx%d at %.1f fps" % (img.shape[1], img.shape[0], self.fps))
                        n, t0 = 0, time.time()
            except CameraNotFound as e:
                self.status = str(e)
                self.hint = ROUTER_HINT if self.link == "router" else DIRECT_HINT
                if not self._said_waiting:
                    self.log("Waiting for the camera. " + self.hint)
                    self._said_waiting = True
                self._pause(2)
            except CameraRefused as e:
                self.status, self.hint = "The camera didn't let this PC connect", REFUSED_HINT[self.link]
                if not self._said_refused:  # say it once per streak, not every 5 s
                    self.log("Camera refused the connection (%s). %s Retrying every 5 s." % (e, self.hint))
                    self._said_refused = True
                self._pause(5)
            except Exception as e:  # Wi-Fi dropped, camera turned off, Bluetooth not ready...
                was_live = self.status == "Live"
                self.status = "Connection lost. Reconnecting..." if was_live else "Couldn't reach the camera. Trying again..."
                self.hint = "" if was_live else (ROUTER_HINT if self.link == "router" else DIRECT_HINT)
                self.log("Connection problem: %s; retrying in 3 s" % e)
                if self._joined_wifi and self.wifi_interface:
                    wifi.disconnect(self.wifi_interface)  # the next attempt wakes the camera over Bluetooth again
                    self._joined_wifi = False
                self._pause(3)
            finally:
                if self.cam:
                    self.cam.close()
                    self.cam = None

    def _pause(self, seconds):
        self._stop.wait(seconds)
