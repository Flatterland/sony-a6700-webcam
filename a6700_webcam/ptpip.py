"""Minimal PTP/IP client for Sony cameras: session setup the way the Camera Remote SDK and
Monitor & Control+ do it, property writes, and live-view frame fetches (GetObject 0xFFFFC002)."""
import socket
import struct
import threading
import time

PTPIP_PORT = 15740
INIT_CMD_REQ, INIT_CMD_ACK, INIT_EVT_REQ, INIT_EVT_ACK, INIT_FAIL = 1, 2, 3, 4, 5
OP_REQ, OP_RESP, EVENT, START_DATA, DATA, CANCEL, END_DATA, PROBE_REQ, PROBE_RESP = 6, 7, 8, 9, 10, 11, 12, 13, 14

RC_OK = 0x2001
LIVEVIEW_HANDLE = 0xFFFFC002
PROP_LIVEVIEW_QUALITY = 0xD26A  # 1 = Low (640x360), 2 = High (1024x576) on the a6700


LIVEVIEW_LOW, LIVEVIEW_HIGH = 1, 2


class PtpIpError(Exception):
    """Protocol or connection failure."""


class CameraRefused(PtpIpError):
    """The camera rejected the connection (another app is connected, or it is not waiting for one)."""


class PtpIpCamera:
    """One PTP/IP connection to a Sony camera (used as a context manager or with connect()/close())."""

    def __init__(self, ip, guid, name, timeout=10.0, port=PTPIP_PORT):
        if len(guid) != 16:
            raise ValueError("guid must be 16 bytes")
        self.ip, self.guid, self.name, self.timeout, self.port = ip, guid, name[:39], timeout, port
        self.cmd = self.evt = None
        self.tid = 0
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- framing
    @staticmethod
    def _recv_exact(sock, n):
        b = bytearray()
        while len(b) < n:
            chunk = sock.recv(n - len(b))
            if not chunk:
                raise PtpIpError("connection closed by camera")
            b += chunk
        return bytes(b)

    def _recv_pkt(self, sock):
        length, ptype = struct.unpack("<II", self._recv_exact(sock, 8))
        return ptype, self._recv_exact(sock, length - 8)

    @staticmethod
    def _send_pkt(sock, ptype, payload=b""):
        sock.sendall(struct.pack("<II", 8 + len(payload), ptype) + payload)

    # ---- connection
    def connect(self, accept_wait=30):
        self.cmd = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        self.cmd.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.cmd.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        name = (self.name + "\0").encode("utf-16-le")
        self._send_pkt(self.cmd, INIT_CMD_REQ, self.guid + name + struct.pack("<I", 0x00010000))
        self.cmd.settimeout(accept_wait)
        ptype, p = self._recv_pkt(self.cmd)
        self.cmd.settimeout(self.timeout)
        if ptype == INIT_FAIL:
            reason = struct.unpack_from("<I", p)[0] if len(p) >= 4 else -1
            raise CameraRefused("camera refused the connection (reason 0x%X)" % reason)
        if ptype != INIT_CMD_ACK:
            raise PtpIpError("unexpected packet type %d during init" % ptype)
        conn_no = struct.unpack_from("<I", p)[0]
        self.evt = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        self._send_pkt(self.evt, INIT_EVT_REQ, struct.pack("<I", conn_no))
        ptype, _ = self._recv_pkt(self.evt)
        if ptype != INIT_EVT_ACK:
            raise PtpIpError("event channel init failed (packet type %d)" % ptype)
        threading.Thread(target=self._event_loop, daemon=True).start()
        self._sony_session()

    def _event_loop(self):
        self.evt.settimeout(1.0)
        while not self._stop.is_set():
            try:
                ptype, _ = self._recv_pkt(self.evt)
            except socket.timeout:
                continue
            except Exception:
                return
            if ptype == PROBE_REQ:
                try:
                    self._send_pkt(self.evt, PROBE_RESP)
                except OSError:
                    return

    def _sony_session(self):
        """OpenSession, SDIO_Connect 1/2, 0x9216, GetExtDeviceInfo(0x12C), SDIO_Connect 3: the order the SDK
        and M&C+ use (captured with spike/ptpip_relay.py, read from M&C+'s code)."""
        code, _, _ = self.transact(0x1002, (1,), tid=0)
        if code not in (RC_OK, 0x201E):  # 0x201E = session already open
            raise PtpIpError("OpenSession failed: 0x%04X" % code)
        for phase in (1, 2):
            code, _, _ = self.transact(0x9201, (phase, 0, 0))
            if code != RC_OK:
                raise PtpIpError("SDIO_Connect(%d) failed: 0x%04X" % (phase, code))
        self.transact(0x9216)
        for _ in range(50):
            code, d, _ = self.transact(0x9202, (0x12C, 1))
            if code == RC_OK and len(d) >= 2 and struct.unpack_from("<H", d)[0] >= 0x12C:
                break
            time.sleep(0.2)
        else:
            raise PtpIpError("camera never reported extension version 300")
        code, _, _ = self.transact(0x9201, (3, 0, 0))
        if code != RC_OK:
            raise PtpIpError("SDIO_Connect(3) failed: 0x%04X" % code)
        time.sleep(0.3)

    # ---- transactions
    def transact(self, opcode, params=(), tid=None, data_out=None):
        with self._lock:
            if tid is None:
                self.tid += 1
                tid = self.tid
            phase = 2 if data_out is not None else 1
            self._send_pkt(self.cmd, OP_REQ, struct.pack("<IHI", phase, opcode, tid)
                           + struct.pack("<%dI" % len(params), *params))
            if data_out is not None:
                self._send_pkt(self.cmd, START_DATA, struct.pack("<IQ", tid, len(data_out)))
                self._send_pkt(self.cmd, END_DATA, struct.pack("<I", tid) + data_out)
            data = bytearray()
            while True:
                ptype, p = self._recv_pkt(self.cmd)
                if ptype == START_DATA:
                    continue
                if ptype in (DATA, END_DATA):
                    data += memoryview(p)[4:]
                    continue
                if ptype == PROBE_REQ:
                    self._send_pkt(self.cmd, PROBE_RESP)
                    continue
                if ptype == OP_RESP:
                    code = struct.unpack_from("<H", p)[0]
                    rparams = struct.unpack_from("<%dI" % ((len(p) - 6) // 4), p, 6)
                    return code, bytes(data), rparams
                raise PtpIpError("unexpected packet type %d in transaction 0x%04X" % (ptype, opcode))

    def set_prop_u16(self, code, value):
        rc, _, _ = self.transact(0x9205, (code,), data_out=struct.pack("<H", value))
        return rc

    def set_liveview_quality(self, quality):
        """LIVEVIEW_HIGH (1024x576 on the a6700) or LIVEVIEW_LOW (640x360)."""
        return self.set_prop_u16(PROP_LIVEVIEW_QUALITY, quality)

    def liveview_jpeg(self):
        """One live-view JPEG, or None if the camera had no new frame ready yet."""
        code, d, _ = self.transact(0x1009, (LIVEVIEW_HANDLE,))
        if code != RC_OK or not d:
            return None
        i = d.find(b"\xff\xd8\xff")
        if i < 0:
            return None
        j = d.rfind(b"\xff\xd9")
        return d[i:j + 2] if j > i else d[i:]

    def close(self):
        self._stop.set()
        try:
            if self.cmd:
                self.cmd.settimeout(1.0)  # don't hang on a dead link
                self.transact(0x1003)
        except Exception:
            pass
        for s in (self.cmd, self.evt):
            try:
                if s:
                    s.close()
            except OSError:
                pass
        self.cmd = self.evt = None
