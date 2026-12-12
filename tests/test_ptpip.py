"""Unit and protocol tests for the PTP/IP client, against the simulated camera."""
import struct
import time
import unittest

import cv2
import numpy as np

from util import GUID, ROOT  # noqa: F401
from fakecam import FakeCamera

from a6700_webcam import ptpip as P


class Framing(unittest.TestCase):
    def test_guid_must_be_16_bytes(self):
        with self.assertRaises(ValueError):
            P.PtpIpCamera("127.0.0.1", b"short", "x")

    def test_name_is_truncated_to_39_chars(self):
        cam = P.PtpIpCamera("127.0.0.1", GUID, "n" * 60)
        self.assertEqual(len(cam.name), 39)

    def test_send_pkt_length_prefix(self):
        class S:
            def sendall(self, b):
                self.b = b
        s = S()
        P.PtpIpCamera._send_pkt(s, P.OP_REQ, b"abc")
        self.assertEqual(struct.unpack("<II", s.b[:8]), (11, P.OP_REQ))
        self.assertEqual(s.b[8:], b"abc")

    def test_recv_exact_raises_on_close(self):
        class S:
            def recv(self, n):
                return b""
        with self.assertRaises(P.PtpIpError):
            P.PtpIpCamera._recv_exact(S(), 4)


class Session(unittest.TestCase):
    def setUp(self):
        self.fc = FakeCamera()

    def tearDown(self):
        self.fc.close()

    def connect(self, name="test-pc"):
        cam = P.PtpIpCamera("127.0.0.1", GUID, name, timeout=5, port=self.fc.port)
        cam.connect(accept_wait=5)
        return cam

    def test_handshake_order_matches_sony_sdk(self):
        cam = self.connect()
        try:
            self.assertEqual(self.fc.ops[:6], [0x1002, 0x9201, 0x9201, 0x9216, 0x9202, 0x9201])
            self.assertEqual(self.fc.clients[0], (GUID, "test-pc"))
        finally:
            cam.close()

    def test_set_liveview_quality_writes_property(self):
        with P.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=self.fc.port) as cam:
            self.assertEqual(cam.set_liveview_quality(P.LIVEVIEW_HIGH), P.RC_OK)
            cam.set_liveview_quality(P.LIVEVIEW_LOW)
        self.assertEqual(self.fc.props[P.PROP_LIVEVIEW_QUALITY], P.LIVEVIEW_LOW)

    def test_liveview_jpeg_strips_header_and_trailer(self):
        cam = self.connect()
        try:
            jpg = cam.liveview_jpeg()
        finally:
            cam.close()
        self.assertTrue(jpg.startswith(b"\xff\xd8\xff"))
        self.assertTrue(jpg.endswith(b"\xff\xd9"))
        img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(img.shape, (576, 1024, 3))

    def test_liveview_not_ready_returns_none(self):
        self.fc.empty_every = 1
        cam = self.connect()
        try:
            self.assertIsNone(cam.liveview_jpeg())
        finally:
            cam.close()

    def test_multi_packet_data_reassembled(self):
        self.fc.chunk = 1000  # the 1024x576 JPEG arrives in dozens of DATA packets
        cam = self.connect()
        try:
            self.assertEqual(cam.liveview_jpeg(), self.fc.jpeg)
        finally:
            cam.close()

    def test_close_sends_close_session(self):
        cam = self.connect()
        cam.close()
        time.sleep(0.2)
        self.assertEqual(self.fc.closed_sessions, 1)
        self.assertIsNone(cam.cmd)

    def test_close_twice_is_harmless(self):
        cam = self.connect()
        cam.close()
        cam.close()

    def test_transaction_ids_increase(self):
        cam = self.connect()
        try:
            t0 = cam.tid
            cam.liveview_jpeg()
            cam.liveview_jpeg()
            self.assertEqual(cam.tid, t0 + 2)
        finally:
            cam.close()


class Failures(unittest.TestCase):
    def test_refused_raises_camera_refused(self):
        with FakeCamera(refuse=True) as fc:
            cam = P.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=fc.port)
            with self.assertRaises(P.CameraRefused):
                cam.connect(accept_wait=5)
            cam.close()

    def test_no_camera_listening(self):
        with FakeCamera() as fc:
            port = fc.port
        cam = P.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=2, port=port)
        with self.assertRaises(OSError):
            cam.connect(accept_wait=2)
        cam.close()

    def test_old_extension_version_rejected(self):
        with FakeCamera(ext_version=0x100) as fc:
            cam = P.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=fc.port)
            with self.assertRaises(P.PtpIpError):
                cam.connect(accept_wait=5)
            cam.close()

    def test_connection_drop_mid_stream_raises(self):
        with FakeCamera(drop_after=2) as fc:
            cam = P.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=fc.port)
            cam.connect(accept_wait=5)
            cam.liveview_jpeg()
            cam.liveview_jpeg()
            with self.assertRaises((P.PtpIpError, OSError)):
                cam.liveview_jpeg()
            cam.close()


if __name__ == "__main__":
    unittest.main()
