"""Integration tests: LiveView and the webcam engine against the simulated camera; the real Softcam DLL."""
import time
import unittest
from unittest import mock

import numpy as np

from util import TempHomeCase, skip_if_webcam_busy, wait_for
from fakecam import FakeCamera

from a6700_webcam import ble, camera, driver, discover, vcam, wifi
from a6700_webcam.camera import LiveView
from a6700_webcam.webcam import Webcam


class FakeOutput:
    """Replaces the virtual webcam: records frames."""
    instances = []

    def __init__(self, w, h, fps, backend="auto"):
        self.width, self.height, self.fps, self.backend, self.device = w, h, fps, "fake", "Fake Cam"
        self.frames, self.closed, self.in_use = [], False, False
        FakeOutput.instances.append(self)

    def send(self, f):
        assert f.shape == (self.height, self.width, 3) and f.dtype == np.uint8
        self.frames.append(f)

    def sleep_until_next_frame(self):
        time.sleep(1 / self.fps)

    def close(self):
        self.closed = True


class LiveViewTests(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.fc = FakeCamera()

    def tearDown(self):
        self.fc.close()
        super().tearDown()

    def lv(self, **kw):
        return LiveView(ip="127.0.0.1", port=self.fc.port, config=self.cfg, log=self.log, **kw)

    def test_context_manager_and_jpegs(self):
        with self.lv() as lv:
            gen = lv.jpegs()
            frames = [next(gen) for _ in range(5)]
        self.assertTrue(all(f.startswith(b"\xff\xd8") for f in frames))
        self.assertEqual(self.fc.props[0xD26A], 2)
        self.assertEqual(lv.status, "Live")

    def test_low_quality(self):
        with self.lv(quality="low"):
            pass
        self.assertEqual(self.fc.props[0xD26A], 1)

    def test_identity_is_stable_across_connections(self):
        with self.lv():
            pass
        with self.lv():
            pass
        self.assertEqual(self.fc.clients[0], self.fc.clients[1])

    def test_background_frames(self):
        lv = self.lv()
        lv.start()
        try:
            self.assertTrue(wait_for(lambda: lv.latest() is not None))
            self.assertEqual(lv.latest().shape, (576, 1024, 3))
        finally:
            lv.close()

    def test_skips_not_ready_frames(self):
        self.fc.empty_every = 2
        lv = self.lv()
        lv.start()
        try:
            self.assertTrue(wait_for(lambda: self.fc.frames_served > 10))
            self.assertEqual(lv.status, "Live")
        finally:
            lv.close()

    def test_reconnects_after_drop(self):
        self.fc.drop_after = 3
        lv = self.lv()
        lv.start()
        try:
            self.assertTrue(wait_for(lambda: self.fc.sessions >= 2 and self.fc.frames_served > 6, timeout=15))
            self.assertTrue(wait_for(lambda: lv.latest() is not None))
            self.assertTrue(any("Connection problem" in m for m in self.logs))
        finally:
            lv.close()

    def test_refused_gives_plain_status_and_hint(self):
        self.fc.refuse = True
        for link in ("direct", "router"):
            lv = self.lv(link=link)
            lv.start()
            try:
                self.assertTrue(wait_for(lambda: lv.status == "The camera didn't let this PC connect"))
                self.assertEqual(lv.hint, camera.REFUSED_HINT[link])
            finally:
                lv.close()

    def test_stop_is_prompt(self):
        lv = self.lv()
        lv.start()
        wait_for(lambda: lv.latest() is not None)
        t = time.time()
        lv.close()
        self.assertLess(time.time() - t, 3)


class RouterModeTests(TempHomeCase):
    def setUp(self):
        super().setUp()
        # never touch this PC's real Wi-Fi adapter from tests
        for name, kw in (("default_interface", {"return_value": "WiFi"}), ("connected_ssid", {"return_value": None}),
                         ("disconnect", {})):
            p = mock.patch.object(wifi, name, **kw)
            p.start()
            self.addCleanup(p.stop)

    def test_discovers_and_saves_ip(self):
        with FakeCamera() as fc, \
                mock.patch.object(discover, "find_cameras", return_value=[("127.0.0.1", "ILCE-6700")]) as find, \
                mock.patch.object(discover, "port_open", return_value=False):
            with LiveView(link="router", port=fc.port, config=self.cfg, log=self.log):
                pass
        find.assert_called_once()
        self.assertEqual(self.cfg.camera()["router_ip"], "127.0.0.1")

    def test_saved_ip_skips_discovery(self):
        self.cfg.set_camera(router_ip="127.0.0.1")
        with FakeCamera() as fc, mock.patch.object(discover, "find_cameras") as find, \
                mock.patch.object(discover, "port_open", return_value=True):
            with LiveView(link="router", port=fc.port, config=self.cfg, log=self.log):
                pass
        find.assert_not_called()

    def test_no_camera_waits_with_hint(self):
        with mock.patch.object(discover, "find_cameras", return_value=[]):
            lv = LiveView(link="router", config=self.cfg, log=self.log)
            lv.start()
            try:
                self.assertTrue(wait_for(lambda: lv.status == "Waiting for the camera on your network"))
                self.assertEqual(lv.hint, camera.ROUTER_HINT)
            finally:
                lv.close()

    def test_bad_link_rejected(self):
        with self.assertRaises(ValueError):
            LiveView(link="usb")


class DirectModeTests(TempHomeCase):
    def test_full_direct_flow(self):
        cw = ble.CameraWifi("AA:BB", "DIRECT-ab12:ILCE-6700", "pass1234")
        with FakeCamera() as fc, mock.patch.object(camera, "CAMERA_IP", "127.0.0.1"), \
                mock.patch.object(ble, "wake_camera_wifi", return_value=cw) as wake, \
                mock.patch.object(wifi, "default_interface", return_value="WiFi"), \
                mock.patch.object(wifi, "connected_ssid", return_value=None), \
                mock.patch.object(wifi, "join") as join, mock.patch.object(wifi, "disconnect") as disc:
            lv = LiveView(link="direct", port=fc.port, config=self.cfg, log=self.log)
            lv.start()
            self.assertTrue(wait_for(lambda: lv.latest() is not None))
            lv.close()
        wake.assert_called_once()
        join.assert_called_once_with("DIRECT-ab12:ILCE-6700", "pass1234", "WiFi", log=self.log)
        disc.assert_called_with("WiFi")  # back to the usual network on stop
        self.assertEqual(self.cfg.camera()["password"], "pass1234")
        self.assertFalse(any("pass1234" in m for m in self.logs), "the Wi-Fi password must never be logged")

    def test_already_on_camera_wifi_skips_bluetooth(self):
        self.cfg.set_camera(ssid="DIRECT-ab12:ILCE-6700", password="x", ble_address="AA")
        with FakeCamera() as fc, mock.patch.object(camera, "CAMERA_IP", "127.0.0.1"), \
                mock.patch.object(ble, "wake_camera_wifi") as wake, \
                mock.patch.object(wifi, "default_interface", return_value="WiFi"), \
                mock.patch.object(wifi, "connected_ssid", return_value="DIRECT-ab12:ILCE-6700"), \
                mock.patch.object(wifi, "disconnect") as disc:
            with LiveView(link="direct", port=fc.port, config=self.cfg, log=self.log):
                pass
        wake.assert_not_called()
        disc.assert_called_with("WiFi")  # the camera's network is no use after Stop, whoever joined it

    def test_camera_not_found_waits_with_hint(self):
        with mock.patch.object(ble, "wake_camera_wifi", side_effect=ble.CameraNotFound("Waiting for the camera")), \
                mock.patch.object(wifi, "default_interface", return_value="WiFi"), \
                mock.patch.object(wifi, "connected_ssid", return_value=None):
            lv = LiveView(link="direct", config=self.cfg, log=self.log)
            lv.start()
            try:
                self.assertTrue(wait_for(lambda: lv.status == "Waiting for the camera"))
                self.assertEqual(lv.hint, camera.DIRECT_HINT)
            finally:
                lv.close()
        self.assertEqual(sum("Waiting for the camera" in m for m in self.logs), 1, "say it once, not every retry")


class EngineTests(TempHomeCase):
    def setUp(self):
        super().setUp()
        FakeOutput.instances.clear()
        self.patch = mock.patch("a6700_webcam.webcam.Camera", FakeOutput)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def test_live_frames_reach_output(self):
        with FakeCamera() as fc:
            wc = Webcam(ip="127.0.0.1", size="1280x720", config=self.cfg, log=self.log)
            wc.lv.port = fc.port
            wc.start()
            try:
                self.assertTrue(wait_for(lambda: wc.state == "live"))
                self.assertTrue(wait_for(lambda: len(FakeOutput.instances[0].frames) > 10))
                self.assertEqual(wc.preview.shape, (720, 1280, 3))
                self.assertEqual(wc.hint, "")
            finally:
                wc.stop()
        self.assertTrue(FakeOutput.instances[0].closed)
        self.assertEqual(wc.state, "stopped")

    def test_placeholder_while_waiting(self):
        with FakeCamera(refuse=True) as fc:
            wc = Webcam(ip="127.0.0.1", size="1024x576", config=self.cfg, log=self.log)
            wc.lv.port = fc.port
            wc.start()
            try:
                self.assertTrue(wait_for(lambda: len(FakeOutput.instances[0].frames) > 5))
                self.assertEqual(wc.state, "waiting")
                self.assertTrue(wait_for(lambda: wc.hint != ""))
            finally:
                wc.stop()

    def test_output_error_reported(self):
        with FakeCamera() as fc:
            wc = Webcam(ip="127.0.0.1", config=self.cfg, log=self.log)
            wc.lv.port = fc.port
            wc.open_output()
            wc.cam.send = mock.Mock(side_effect=RuntimeError("boom"))
            wc.start()
            try:
                self.assertTrue(wait_for(lambda: wc.state == "error"))
                self.assertNotIn("boom", wc.status)  # plain message for users; detail goes to the log
                self.assertTrue(any("boom" in m for m in self.logs))
            finally:
                wc.stop()


class SoftcamTests(unittest.TestCase):
    """Drives the real renamed Softcam DLL (sender side works without registering the camera)."""

    def setUp(self):
        skip_if_webcam_busy(self)
        self.p = mock.patch.object(driver, "sender_dll", return_value=str(driver.BIN / "x64" / driver.DLL_NAME))
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_send_frames_paced(self):
        with vcam.Camera(1280, 720, 30, backend="softcam") as cam:
            self.assertEqual(cam.device, "Sony a6700 Webcam")
            frame = np.zeros((720, 1280, 3), np.uint8)
            t = time.perf_counter()
            for _ in range(15):
                cam.send(frame)
                cam.sleep_until_next_frame()
            dt = time.perf_counter() - t
            self.assertFalse(cam.in_use)  # no video app has opened it
        self.assertGreater(dt, 0.35)  # 15 frames at 30 fps is about 0.5 s
        self.assertLess(dt, 0.8)

    def test_single_instance(self):
        with vcam.Camera(640, 360, 30, backend="softcam"):
            with self.assertRaises(vcam.VirtualCameraError):
                vcam.Camera(640, 360, 30, backend="softcam")
        vcam.Camera(640, 360, 30, backend="softcam").close()  # free again after close

    def test_frame_validation(self):
        with vcam.Camera(640, 360, 30, backend="softcam") as cam:
            for bad in (np.zeros((360, 640), np.uint8), np.zeros((360, 640, 3), np.float32),
                        np.zeros((720, 1280, 3), np.uint8)):
                with self.assertRaises(ValueError):
                    cam.send(bad)

    def test_non_contiguous_frame_accepted(self):
        with vcam.Camera(640, 360, 30, backend="softcam") as cam:
            big = np.zeros((360, 1280, 3), np.uint8)
            cam.send(big[:, ::2])

    def test_size_must_be_multiple_of_4(self):
        with self.assertRaises(vcam.VirtualCameraError):
            vcam.Camera(642, 360, 30, backend="softcam")

    def test_not_installed_message(self):
        with mock.patch.object(driver, "sender_dll", return_value=None):
            with self.assertRaises(vcam.VirtualCameraError):
                vcam.Camera(640, 360, 30, backend="softcam")


class PyVirtualCamFallbackTests(unittest.TestCase):
    def test_obs_fallback_if_available(self):
        try:
            cam = vcam.Camera(640, 360, 30, backend="pyvirtualcam")
        except vcam.VirtualCameraError as e:
            self.skipTest("no OBS Virtual Camera: %s" % e)
        with cam:
            cam.send(np.zeros((360, 640, 3), np.uint8))
            t = time.perf_counter()
            for _ in range(6):
                cam.sleep_until_next_frame()
            self.assertGreater(time.perf_counter() - t, 0.12)

    def test_auto_picks_softcam_when_installed(self):
        skip_if_webcam_busy(self)
        with mock.patch.object(driver, "is_installed", return_value=True), \
                mock.patch.object(driver, "sender_dll", return_value=str(driver.BIN / "x64" / driver.DLL_NAME)):
            with vcam.Camera(640, 360, 30) as cam:
                self.assertEqual(cam.backend, "softcam")


if __name__ == "__main__":
    unittest.main()
