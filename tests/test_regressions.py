"""Regression tests: one per bug found while building this app, so they can't come back."""
import time
import unittest
from unittest import mock

import numpy as np

from util import GUID, TempHomeCase, skip_if_webcam_busy
from fakecam import FakeCamera

from a6700_webcam import ble, driver, ptpip, vcam
from a6700_webcam.config import Config
from a6700_webcam.webcam import fit


class Regressions(TempHomeCase):
    def test_ble_text_header_with_printable_length_byte(self):
        """CC06/CC07 start with a 3-byte header. A length byte >= 0x20 is printable and was kept in the text."""
        raw = b"\x01\x24\x00" + b"A" * 36  # 0x24 == '$'
        self.assertEqual(ble._text(raw), "A" * 36)

    def test_config_password_with_percent_sign(self):
        """configparser interpolation choked on '%' in a Wi-Fi password."""
        self.cfg.set_camera(password="50%off%%x")
        self.assertEqual(Config(self.cfg.path).camera()["password"], "50%off%%x")

    def test_4_3_frame_not_stretched(self):
        """The camera sometimes sends 1024x768; it must be letterboxed, not stretched."""
        img = np.zeros((768, 1024, 3), np.uint8)
        img[:, :] = 255
        out = fit(img, 1280, 720)
        self.assertEqual(int((out[360] == 255).all(axis=1).sum()), 960)  # 1024 * 720/768

    def test_liveview_garbage_around_jpeg(self):
        """Live-view data has a header and trailer around the JPEG."""
        with FakeCamera() as fc:
            with ptpip.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=fc.port) as cam:
                self.assertEqual(cam.liveview_jpeg(), fc.jpeg)

    def test_softcam_not_double_paced(self):
        """Softcam paces inside send(); sleep_until_next_frame() must not wait again (halved the frame rate)."""
        skip_if_webcam_busy(self)
        with mock.patch.object(driver, "sender_dll", return_value=str(driver.BIN / "x64" / driver.DLL_NAME)):
            with vcam.Camera(640, 360, 30, backend="softcam") as cam:
                t = time.perf_counter()
                cam.sleep_until_next_frame()
                self.assertLess(time.perf_counter() - t, 0.01)

    def test_saved_bluetooth_address_but_camera_off(self):
        """With a saved address and the camera off, it showed 'Connection lost' errors instead of 'Waiting'."""
        from test_units import FakeBleakModule
        import asyncio
        import sys

        fake = FakeBleakModule(present=False)
        with mock.patch.dict(sys.modules, {"bleak": fake.module}), mock.patch.object(asyncio, "sleep",
                                                                                     new=mock.AsyncMock()):
            with self.assertRaises(ble.CameraNotFound):
                ble.wake_camera_wifi("AA:BB", log=lambda m: None)

    def run_wake(self, fake, address="AA:BB"):
        import asyncio
        import sys
        with mock.patch.dict(sys.modules, {"bleak": fake.module}), \
                mock.patch.object(asyncio, "sleep", new=mock.AsyncMock()) as slept:
            result = ble.wake_camera_wifi(address, log=self.log)
        return result, slept

    def test_bluetooth_first_connect_failure_retried_at_once(self):
        """Windows failed the first Bluetooth connect every time; we waited 3 s and rescanned (about 10 s lost)."""
        from test_units import FakeBleakModule
        fake = FakeBleakModule(fail_first=2)
        cw, slept = self.run_wake(fake)
        self.assertEqual((cw.ssid, fake.connects), ("DIRECT-ab12:ILCE-6700", 3))
        retry_waits = [c.args[0] for c in slept.call_args_list if c.args[0] == ble.RETRY_DELAY]
        self.assertEqual(len(retry_waits), 2)
        self.assertEqual(sum("connecting" in m for m in self.logs), 1, "one log line, not one per retry")

    def test_bluetooth_gives_up_after_attempts(self):
        from test_units import FakeBleakModule
        fake = FakeBleakModule(fail_first=99)
        with self.assertRaises(OSError):
            self.run_wake(fake)
        self.assertEqual(fake.connects, ble.CONNECT_ATTEMPTS)

    def test_non_sony_device_not_retried(self):
        from test_units import FakeBleakModule
        fake = FakeBleakModule(sony=False)
        with self.assertRaises(ble.NotSonyCamera):
            self.run_wake(fake)
        self.assertEqual(fake.connects, 1)

    def test_refusal_log_fits_mode_and_is_not_repeated(self):
        """Router mode logged 'is another app connected to it?' every 5 s; the real cause there is pairing."""
        from camera_helpers import refused_logs
        for link in ("router", "direct"):
            logs = refused_logs(self, link)
            refused = [m for m in logs if "refused" in m]
            self.assertEqual(len(refused), 1, logs)
            from a6700_webcam import camera
            self.assertIn(camera.REFUSED_HINT[link], refused[0])
            if link == "router":
                self.assertNotIn("another app", refused[0])
                self.assertIn("Pairing", refused[0])

    # ---- router mode connected through the camera's own Wi-Fi after a direct session (user report)
    def wifi_state(self, on_camera=True):
        """Fake Wi-Fi adapter: on the camera's network until disconnect() is called."""
        state = {"ssid": "DIRECT-ab12:ILCE-6700" if on_camera else None}
        disconnect = mock.Mock(side_effect=lambda iface: state.update(ssid=None))
        patches = [mock.patch("a6700_webcam.wifi.default_interface", return_value="WiFi"),
                   mock.patch("a6700_webcam.wifi.connected_ssid", side_effect=lambda iface: state["ssid"]),
                   mock.patch("a6700_webcam.wifi.disconnect", disconnect)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return state, disconnect

    def test_router_mode_leaves_camera_wifi_before_searching(self):
        from a6700_webcam import discover
        from a6700_webcam.camera import LiveView
        state, disconnect = self.wifi_state(on_camera=True)
        seen = []
        with FakeCamera() as fc, mock.patch.object(discover, "port_open", return_value=False), \
                mock.patch.object(discover, "find_cameras",
                                  side_effect=lambda log: seen.append(state["ssid"]) or [("127.0.0.1", "ILCE-6700")]):
            with LiveView(link="router", port=fc.port, config=self.cfg, log=self.log):
                pass
        disconnect.assert_called_with("WiFi")
        self.assertEqual(seen, [None], "the search must run after leaving the camera's network")

    def test_router_mode_never_uses_camera_direct_address(self):
        from a6700_webcam import discover
        from a6700_webcam.camera import CAMERA_IP, LiveView
        self.wifi_state(on_camera=False)
        self.cfg.set_camera(router_ip=CAMERA_IP)  # left over from the bug
        with FakeCamera() as fc, mock.patch.object(discover, "port_open", return_value=True), \
                mock.patch.object(discover, "find_cameras",
                                  return_value=[(CAMERA_IP, "PTP/IP device"), ("127.0.0.1", "ILCE-6700")]):
            with LiveView(link="router", port=fc.port, config=self.cfg, log=self.log) as lv:
                self.assertEqual(lv.status, "Live")
        self.assertEqual(self.cfg.camera()["router_ip"], "127.0.0.1")

    def test_router_mode_only_camera_direct_address_found_waits(self):
        from a6700_webcam import ble, discover
        from a6700_webcam.camera import CAMERA_IP, LiveView
        self.wifi_state(on_camera=False)
        with mock.patch.object(discover, "find_cameras", return_value=[(CAMERA_IP, "PTP/IP device")]):
            lv = LiveView(link="router", config=self.cfg, log=self.log)
            with self.assertRaises(ble.CameraNotFound):
                lv._find_on_network()
        self.assertNotIn("router_ip", self.cfg.camera())

    def test_stop_leaves_camera_wifi_even_if_already_on_it(self):
        from a6700_webcam.camera import LiveView
        state, disconnect = self.wifi_state(on_camera=True)
        lv = LiveView(link="direct", config=self.cfg, log=self.log)
        lv.close()
        disconnect.assert_called_with("WiFi")
        self.assertIsNone(state["ssid"])

    def test_stop_during_wifi_join_does_not_stay_on_camera_wifi(self):
        from a6700_webcam import ble
        from a6700_webcam.camera import LiveView
        state, disconnect = self.wifi_state(on_camera=False)
        lv = LiveView(link="direct", config=self.cfg, log=self.log)

        def join(ssid, password, iface, log):  # Stop is pressed while Windows is still joining
            state["ssid"] = ssid
            lv._stop.set()

        cw = ble.CameraWifi("AA", "DIRECT-ab12:ILCE-6700", "pw")
        with mock.patch.object(ble, "wake_camera_wifi", return_value=cw), \
                mock.patch("a6700_webcam.wifi.join", side_effect=join):
            with self.assertRaises(ble.CameraNotFound):
                lv._reach_camera()
        disconnect.assert_called_with("WiFi")
        self.assertIsNone(state["ssid"])

    def test_router_mode_does_not_touch_home_wifi(self):
        """Leaving is only for the camera's own network, never the user's normal Wi-Fi."""
        from a6700_webcam import discover
        from a6700_webcam.camera import LiveView
        self.wifi_state(on_camera=False)
        with mock.patch("a6700_webcam.wifi.connected_ssid", return_value="HomeNet"), \
                mock.patch("a6700_webcam.wifi.disconnect") as disconnect, \
                mock.patch.object(discover, "find_cameras", return_value=[]):
            lv = LiveView(link="router", config=self.cfg, log=self.log)
            with self.assertRaises(Exception):
                lv._find_on_network()
            lv.close()
        disconnect.assert_not_called()

    def test_close_on_dead_connection_is_quick(self):
        """close() sends CloseSession; on a dead link it must not hang for the full socket timeout."""
        with FakeCamera() as fc:
            cam = ptpip.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=10, port=fc.port)
            cam.connect(accept_wait=5)
            fc.mute = True  # camera stops answering but keeps the socket open
            t = time.time()
            cam.close()
            self.assertLess(time.time() - t, 2.5)

    def test_guide_install_page_says_skip(self):
        """The install page's button said 'Next' instead of 'Skip'."""
        import tkinter as tk
        from a6700_webcam import ui

        with mock.patch.object(driver, "is_installed", return_value=False):
            root = tk.Tk()
            try:
                app = ui.App(root)
                g = ui.Guide(app, "install")
                self.assertEqual(g.next_btn.cget("text"), "Skip")
                g.destroy()
            finally:
                root.destroy()

    def test_status_text_has_no_protocol_jargon(self):
        """Status lines are shown to users: no opcodes or exception text."""
        with FakeCamera(refuse=True) as fc:
            from a6700_webcam.camera import LiveView
            from util import wait_for
            lv = LiveView(ip="127.0.0.1", port=fc.port, config=self.cfg, log=self.log)
            lv.start()
            try:
                wait_for(lambda: "didn't" in lv.status)
                for word in ("0x", "SDIO", "PTP", "Init_Fail", "Errno"):
                    self.assertNotIn(word, lv.status + lv.hint)
            finally:
                lv.close()


if __name__ == "__main__":
    unittest.main()
