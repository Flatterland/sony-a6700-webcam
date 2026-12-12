"""A simulated Sony camera speaking PTP/IP on localhost, for integration tests.

It answers the session handshake the way the a6700 does, records property writes, and serves live-view JPEGs
(wrapped in a header and trailer like the real camera, split over several DATA packets).
"""
from __future__ import annotations

import socket
import struct
import threading

import cv2
import numpy as np

from a6700_webcam import ptpip as P


def make_jpeg(w=1024, h=576, value=None, seq=0):
    img = np.zeros((h, w, 3), np.uint8)
    img[:, :, 0] = np.linspace(0, 255, w, dtype=np.uint8)
    img[:, :, 1] = value if value is not None else (seq * 7) % 256
    cv2.putText(img, str(seq), (20, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 5)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


class FakeCamera:
    def __init__(self, refuse=False, frame_size=(1024, 576), drop_after=None, ext_version=0x12C, chunk=16384,
                 empty_every=0):
        self.refuse = refuse
        self.frame_size = frame_size
        self.drop_after = drop_after      # close the connection after this many frames (once)
        self.ext_version = ext_version
        self.chunk = chunk
        self.empty_every = empty_every    # every Nth live-view request returns "no frame yet"
        self.mute = False                 # stop answering (but keep connections open)
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.props: dict[int, int] = {}
        self.ops: list[int] = []
        self.clients: list[tuple[bytes, str]] = []  # (guid, name) from each Init_Command_Request
        self.sessions = 0
        self.frames_served = 0
        self.closed_sessions = 0
        self._dropped = False
        self._stop = threading.Event()
        self._socks: list[socket.socket] = []
        self.jpeg = make_jpeg(*frame_size)
        threading.Thread(target=self._accept, daemon=True).start()

    # ---- helpers
    @staticmethod
    def _recv_exact(s, n):
        b = bytearray()
        while len(b) < n:
            c = s.recv(n - len(b))
            if not c:
                raise ConnectionError
            b += c
        return bytes(b)

    def _recv(self, s):
        ln, t = struct.unpack("<II", self._recv_exact(s, 8))
        return t, self._recv_exact(s, ln - 8)

    @staticmethod
    def _send(s, t, p=b""):
        s.sendall(struct.pack("<II", 8 + len(p), t) + p)

    def _resp(self, s, tid, code=P.RC_OK, params=()):
        self._send(s, P.OP_RESP, struct.pack("<HI", code, tid) + struct.pack("<%dI" % len(params), *params))

    def _data(self, s, tid, data):
        self._send(s, P.START_DATA, struct.pack("<IQ", tid, len(data)))
        parts = [data[i:i + self.chunk] for i in range(0, len(data), self.chunk)] or [b""]
        for part in parts[:-1]:
            self._send(s, P.DATA, struct.pack("<I", tid) + part)
        self._send(s, P.END_DATA, struct.pack("<I", tid) + parts[-1])

    # ---- server
    def _accept(self):
        while not self._stop.is_set():
            try:
                s, _ = self.srv.accept()
            except OSError:
                return
            self._socks.append(s)
            threading.Thread(target=self._serve, args=(s,), daemon=True).start()

    def _serve(self, s):
        try:
            t, p = self._recv(s)
            if t == P.INIT_EVT_REQ:
                self._send(s, P.INIT_EVT_ACK)
                while not self._stop.is_set():  # event channel: idle until closed
                    if not s.recv(64):
                        return
                return
            if t != P.INIT_CMD_REQ:
                return
            name = p[16:-4].decode("utf-16-le").rstrip("\0")
            self.clients.append((p[:16], name))
            if self.refuse:
                self._send(s, P.INIT_FAIL, struct.pack("<I", 1))
                return
            self._send(s, P.INIT_CMD_ACK, struct.pack("<I", 1) + bytes(16) + "ILCE-6700\0".encode("utf-16-le")
                       + struct.pack("<I", 0x00010000))
            self._ops(s)
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                s.close()
            except OSError:
                pass

    def _ops(self, s):
        n_lv = 0
        while not self._stop.is_set():
            t, p = self._recv(s)
            if t != P.OP_REQ:
                continue
            phase, op, tid = struct.unpack_from("<IHI", p)
            params = struct.unpack_from("<%dI" % ((len(p) - 10) // 4), p, 10)
            self.ops.append(op)
            if self.mute:  # simulate a camera that went silent but kept the socket open
                continue
            if phase == 2:  # host sends data
                self._recv(s)  # START_DATA
                _, d = self._recv(s)  # END_DATA
                payload = d[4:]
                if op == 0x9205 and params:
                    self.props[params[0]] = struct.unpack_from("<H", payload)[0]
                self._resp(s, tid)
                continue
            if op == 0x1002:
                self.sessions += 1
                self._resp(s, tid)
            elif op in (0x9201, 0x9216):
                self._resp(s, tid)
            elif op == 0x9202:
                self._data(s, tid, struct.pack("<H", self.ext_version) + bytes(30))
                self._resp(s, tid)
            elif op == 0x1009:
                n_lv += 1
                if self.empty_every and n_lv % self.empty_every == 0:
                    self._resp(s, tid, 0xA1A2)  # Sony: live view not ready
                    continue
                if self.drop_after is not None and not self._dropped and self.frames_served >= self.drop_after:
                    self._dropped = True
                    s.close()
                    return
                self.frames_served += 1
                self._data(s, tid, b"\x00" * 136 + self.jpeg + b"\x00" * 13)  # header + JPEG + trailer
                self._resp(s, tid)
            elif op == 0x1003:
                self.closed_sessions += 1
                self._resp(s, tid)
                return
            else:
                self._resp(s, tid, 0x2005)  # operation not supported

    def close(self):
        self._stop.set()
        try:
            self.srv.close()
        except OSError:
            pass
        for s in self._socks:
            try:
                s.close()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
