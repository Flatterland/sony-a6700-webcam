"""Unit tests: settings, Bluetooth decoding, Wi-Fi (netsh parsing), discovery, frame fitting, driver scripts, CLI."""
import asyncio
import http.server
import io
import os
import sys
import threading
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

from util import TempHomeCase

from a6700_webcam import app, ble, discover, driver, wifi
from a6700_webcam.config import Config
from a6700_webcam.webcam import fit, placeholder


class ConfigTests(TempHomeCase):
    def test_identity_is_created_once_and_persisted(self):
        g1, n1 = self.cfg.identity()
        g2, n2 = Config(self.cfg.path).identity()
        self.assertEqual(len(g1), 16)
        self.assertEqual((g1, n1), (g2, n2))
        self.assertLessEqual(len(n1), 39)

    def test_camera_details_roundtrip_and_forget(self):
        self.cfg.set_camera(ssid="DIRECT-ab:ILCE-6700", password="secret12", ble_address="AA:BB")
        self.assertEqual(Config(self.cfg.path).camera()["ssid"], "DIRECT-ab:ILCE-6700")
        self.cfg.forget_camera()
        self.assertEqual(Config(self.cfg.path).camera(), {})

    def test_forget_keeps_identity_and_settings(self):
        g, _ = self.cfg.identity()
        self.cfg.set_settings(link="router")
        self.cfg.set_camera(ssid="x")
        self.cfg.forget_camera()
        c = Config(self.cfg.path)
        self.assertEqual(c.identity()[0], g)
        self.assertEqual(c.settings()["link"], "router")

    def test_none_values_are_ignored(self):
        self.cfg.set_camera(ssid="a", password=None)
        self.assertNotIn("password", self.cfg.camera())

    def test_home_env_override(self):
        from a6700_webcam import config
        self.assertEqual(str(config.home()), self.home)


class BleTextTests(unittest.TestCase):
    def test_strips_header(self):
        self.assertEqual(ble._text(b"\x01\x15\x00DIRECT-ab12:ILCE-6700"), "DIRECT-ab12:ILCE-6700")

    def test_plain_text_unchanged(self):
        self.assertEqual(ble._text(b"abcdefgh"), "abcdefgh")


class FakeChar:
    def __init__(self, uuid):
        self.uuid = uuid


class FakeBleakModule:
    """Stands in for the bleak package: one camera that answers the Sony Wi-Fi characteristics."""

    def __init__(self, present=True, ssid=b"\x01\x15\x00DIRECT-ab12:ILCE-6700", password=b"\x01\x08\x00pass1234",
                 fail_first=0, sony=True):
        self.present, self.ssid, self.password = present, ssid, password
        self.fail_first, self.sony, self.connects = fail_first, sony, 0
        self.writes = []
        mod = self

        class Scanner:
            @staticmethod
            async def find_device_by_address(address, timeout=10):
                return address if mod.present else None

            @staticmethod
            async def discover(timeout=8, return_adv=True):
                if not mod.present:
                    return {}
                dev = types.SimpleNamespace(name="ILCE-6700")
                adv = types.SimpleNamespace(manufacturer_data={0x012D: b"\x03"}, local_name="ILCE-6700", rssi=-50)
                return {"AA:BB:CC:DD:EE:FF": (dev, adv)}

        class Client:
            def __init__(self, device, timeout=30):
                chars = ("ee01", "cc06", "cc07", "cc08", "cc0c") if mod.sony else ("180a",)
                svc = types.SimpleNamespace(characteristics=[FakeChar("0000%s-0000-1000-8000-00805f9b34fb" % c)
                                                             for c in chars])
                self.services = [svc]

            async def __aenter__(self):
                mod.connects += 1
                if mod.connects <= mod.fail_first:
                    raise OSError("[WinError -2147483629] The object has been closed.")
                return self

            async def __aexit__(self, *a):
                return False

            async def pair(self):
                raise NotImplementedError

            async def write_gatt_char(self, ch, data, response=True):
                mod.writes.append((ch.uuid[4:8], bytes(data)))

            async def read_gatt_char(self, ch):
                return mod.ssid if "cc06" in ch.uuid else mod.password

        self.module = types.SimpleNamespace(BleakClient=Client, BleakScanner=Scanner)


class BleWakeTests(unittest.TestCase):
    def run_wake(self, fake, address=None):
        with mock.patch.dict(sys.modules, {"bleak": fake.module}), mock.patch.object(asyncio, "sleep",
                                                                                     new=mock.AsyncMock()):
            return ble.wake_camera_wifi(address, log=lambda m: None)

    def test_wake_by_scan(self):
        fake = FakeBleakModule()
        cw = self.run_wake(fake)
        self.assertEqual((cw.address, cw.ssid, cw.password), ("AA:BB:CC:DD:EE:FF", "DIRECT-ab12:ILCE-6700", "pass1234"))
        self.assertEqual(fake.writes, [("ee01", ble.REGISTER), ("cc08", ble.WIFI_ON)])

    def test_wake_saved_address(self):
        cw = self.run_wake(FakeBleakModule(), address="11:22")
        self.assertEqual(cw.address, "11:22")

    def test_camera_absent_raises_not_found(self):
        for addr in (None, "11:22"):
            with self.assertRaises(ble.CameraNotFound):
                self.run_wake(FakeBleakModule(present=False), address=addr)

    def test_scan_lists_sony_only(self):
        fake = FakeBleakModule()
        with mock.patch.dict(sys.modules, {"bleak": fake.module}):
            cams = ble.scan(0.1)
        self.assertEqual([c.name for c in cams], ["ILCE-6700"])


NETSH_CONNECTED = """
There is 1 interface on the system:

    Name                   : WiFi
    Description            : Intel(R) Wi-Fi 6 AX200 160MHz
    GUID                   : 1234
    State                  : connected
    SSID                   : DIRECT-ab12:ILCE-6700
    BSSID                  : de:fe:23:e0:7d:a5
"""
NETSH_TWO = """
    Name                   : WiFi
    State                  : disconnected

    Name                   : Wi-Fi 2
    State                  : connected
    SSID                   : HomeNet
"""


class WifiTests(unittest.TestCase):
    def test_parse_interfaces(self):
        with mock.patch.object(wifi, "_netsh", return_value=NETSH_TWO):
            ifs = wifi.interfaces()
            self.assertEqual([i["name"] for i in ifs], ["WiFi", "Wi-Fi 2"])
            self.assertEqual(wifi.connected_ssid("Wi-Fi 2"), "HomeNet")
            self.assertIsNone(wifi.connected_ssid("WiFi"))
            self.assertEqual(wifi.default_interface(), "WiFi")

    def test_ssid_with_colon_and_bssid_ignored(self):
        with mock.patch.object(wifi, "_netsh", return_value=NETSH_CONNECTED):
            self.assertEqual(wifi.connected_ssid("WiFi"), "DIRECT-ab12:ILCE-6700")

    def test_no_adapter(self):
        with mock.patch.object(wifi, "_netsh", return_value="There is no wireless interface on the system."):
            with self.assertRaises(RuntimeError):
                wifi.default_interface()

    def test_join_writes_escaped_profile_and_connects(self):
        seen = {}

        def fake_netsh(*args):
            if args[:2] == ("add", "profile"):
                path = args[2].split("=", 1)[1]
                seen["xml"] = Path(path).read_text(encoding="utf-8")
            if args[0] == "connect":
                seen["connect"] = args
            return ""

        states = iter([None, "A&B<net>", "A&B<net>"])
        with mock.patch.object(wifi, "_netsh", side_effect=fake_netsh), \
                mock.patch.object(wifi, "connected_ssid", side_effect=lambda i: next(states)), \
                mock.patch.object(wifi.time, "sleep"):
            wifi.join("A&B<net>", 'p"w&<>', "WiFi", log=lambda m: None)
        self.assertIn("<name>A&amp;B&lt;net&gt;</name>", seen["xml"])
        self.assertIn("<keyMaterial>p\"w&amp;&lt;&gt;</keyMaterial>", seen["xml"])
        self.assertIn("<connectionMode>manual</connectionMode>", seen["xml"])
        self.assertEqual(seen["connect"], ("connect", "name=A&B<net>", "interface=WiFi"))

    def test_join_profile_file_removed(self):
        paths = []

        def fake_netsh(*args):
            if args[:2] == ("add", "profile"):
                paths.append(args[2].split("=", 1)[1])
            return ""

        states = iter([None, "net"])
        with mock.patch.object(wifi, "_netsh", side_effect=fake_netsh), \
                mock.patch.object(wifi, "connected_ssid", side_effect=lambda i: next(states)), \
                mock.patch.object(wifi.time, "sleep"):
            wifi.join("net", "password", "WiFi", log=lambda m: None)
        self.assertFalse(os.path.exists(paths[0]))  # the file held the password

    def test_join_already_connected_does_nothing(self):
        with mock.patch.object(wifi, "connected_ssid", return_value="net"), \
                mock.patch.object(wifi, "_netsh") as n:
            wifi.join("net", "pw", "WiFi")
        n.assert_not_called()

    def test_join_timeout(self):
        with mock.patch.object(wifi, "_netsh", return_value=""), \
                mock.patch.object(wifi, "connected_ssid", return_value=None):
            with self.assertRaises(RuntimeError):
                wifi.join("net", "pw", "WiFi", log=lambda m: None, timeout=0.3)


class DescriptionHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b"<root><device><manufacturer>Sony Corporation</manufacturer><friendlyName>ILCE-6700</friendlyName>"
                b"</device></root>") if self.path == "/sony.xml" else b"<root><manufacturer>Other</manufacturer></root>"
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class DiscoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.HTTPServer(("127.0.0.1", 0), DescriptionHandler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def test_describe_sony(self):
        self.assertEqual(discover._describe(self.base + "/sony.xml"), "ILCE-6700")

    def test_describe_other_and_unreachable(self):
        self.assertIsNone(discover._describe(self.base + "/other.xml"))
        self.assertIsNone(discover._describe("http://127.0.0.1:1/x.xml"))

    def test_local_ipv4_private_only(self):
        import ipaddress
        for a in discover.local_ipv4():
            ip = ipaddress.IPv4Address(a)
            self.assertTrue(ip.is_private and not ip.is_loopback and not ip.is_link_local, a)

    def test_port_open(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        try:
            self.assertTrue(discover.port_open("127.0.0.1", s.getsockname()[1]))
        finally:
            s.close()
        self.assertFalse(discover.port_open("127.0.0.1", 1, timeout=0.2))

    def test_find_prefers_ssdp_then_scans(self):
        with mock.patch.object(discover, "ssdp_search", return_value=[("10.0.0.5", "ILCE-6700")]), \
                mock.patch.object(discover, "port_open", return_value=True), \
                mock.patch.object(discover, "port_scan") as scan:
            self.assertEqual(discover.find_cameras(), [("10.0.0.5", "ILCE-6700")])
            scan.assert_not_called()
        with mock.patch.object(discover, "ssdp_search", return_value=[]), \
                mock.patch.object(discover, "port_scan", return_value=["10.0.0.9"]):
            self.assertEqual(discover.find_cameras(), [("10.0.0.9", "PTP/IP device")])

    def test_port_scan_covers_subnet(self):
        with mock.patch.object(discover, "local_ipv4", return_value=["192.168.1.20"]), \
                mock.patch.object(discover, "port_open", side_effect=lambda h: h == "192.168.1.77"):
            self.assertEqual(discover.port_scan(), ["192.168.1.77"])


class FitTests(unittest.TestCase):
    def test_same_size_passthrough(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        self.assertIs(fit(img, 1280, 720), img)

    def test_upscale_16_9(self):
        out = fit(np.full((576, 1024, 3), 200, np.uint8), 1280, 720)
        self.assertEqual(out.shape, (720, 1280, 3))
        self.assertTrue((out == 200).all())

    def test_4_3_letterboxed(self):
        out = fit(np.full((768, 1024, 3), 200, np.uint8), 1280, 720)
        self.assertEqual(out.shape, (720, 1280, 3))
        self.assertTrue((out[:, :100] == 0).all() and (out[:, -100:] == 0).all())  # side bars
        self.assertTrue((out[:, 640] == 200).all())

    def test_placeholder(self):
        for w, h in ((1280, 720), (1024, 576), (1920, 1080)):
            p = placeholder(w, h, "Looking for your camera...")
            self.assertEqual((p.shape, p.dtype), ((h, w, 3), np.uint8))


class DriverTests(unittest.TestCase):
    def test_install_script(self):
        captured = {}
        with mock.patch.object(driver, "_run_elevated", side_effect=lambda s: captured.setdefault("s", s) and 0), \
                mock.patch.object(driver, "is_installed", return_value=True):
            self.assertTrue(driver.install())
        s = captured["s"]
        self.assertIn(r"System32\regsvr32.exe" + '" /s', s)
        self.assertIn(r"SysWOW64\regsvr32.exe" + '" /s', s)
        self.assertIn(str(driver.INSTALL_DIR), s)
        self.assertIn("|| exit /b", s)

    def test_uninstall_script(self):
        captured = {}
        with mock.patch.object(driver, "_run_elevated", side_effect=lambda s: captured.setdefault("s", s) and 0), \
                mock.patch.object(driver, "is_installed", return_value=False):
            self.assertTrue(driver.uninstall())
        self.assertIn("/s /u", captured["s"])
        self.assertIn("rmdir /s /q", captured["s"])

    def test_install_fails_when_cancelled(self):
        with mock.patch.object(driver, "_run_elevated", return_value=1223), \
                mock.patch.object(driver, "is_installed", return_value=False):
            self.assertFalse(driver.install())

    def test_missing_dll(self):
        with mock.patch.object(driver, "BIN", Path("Z:/nowhere")):
            with self.assertRaises(FileNotFoundError):
                driver.install()

    def test_bundled_dlls_present(self):
        for arch in ("x64", "x86"):
            self.assertTrue((driver.BIN / arch / driver.DLL_NAME).exists(), arch)
        self.assertTrue((driver.BIN / "SOFTCAM_LICENSE.txt").exists())

    def test_registry_lookup_unknown_clsid(self):
        with mock.patch.object(driver, "CLSID", "{00000000-0000-0000-0000-00000000ABCD}"):
            self.assertIsNone(driver.sender_dll())


class CliTests(TempHomeCase):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            try:
                rc = app.main(list(args))
            except SystemExit as e:
                rc = e.code
        return rc, buf.getvalue()

    def test_version(self):
        rc, out = self.run_cli("--version")
        self.assertEqual(rc, 0)

    def test_forget(self):
        Config().set_camera(ssid="x")
        rc, out = self.run_cli("forget")
        self.assertIn("Forgot", out)
        self.assertEqual(Config().camera(), {})

    def test_bad_size_rejected(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            rc, _ = self.run_cli("run", "--size", "800x600")
        self.assertEqual(rc, 2)

    def test_check_offline(self):
        with mock.patch.object(wifi, "interfaces", return_value=[]), \
                mock.patch.object(ble, "scan", side_effect=RuntimeError("no adapter")):
            rc, out = self.run_cli("check")
        self.assertIn("only router mode", out)
        self.assertIn("Python package numpy", out)

    def test_find_none(self):
        with mock.patch.object(discover, "find_cameras", return_value=[]):
            rc, out = self.run_cli("find")
        self.assertIn("none found", out)


if __name__ == "__main__":
    unittest.main()
