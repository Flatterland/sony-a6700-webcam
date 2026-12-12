"""Shared test helpers: an isolated settings folder per test, and waiting for a condition."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from a6700_webcam.config import Config  # noqa: E402

GUID = bytes(range(16))


def wait_for(cond, timeout=10.0, step=0.02):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def skip_if_webcam_busy(case):
    """Softcam allows one sender per PC: skip (not fail) when a running copy of the app already owns the webcam."""
    from unittest import mock
    from a6700_webcam import driver, vcam
    with mock.patch.object(driver, "sender_dll", return_value=str(driver.BIN / "x64" / driver.DLL_NAME)):
        try:
            vcam.Camera(640, 360, 30, backend="softcam").close()
        except vcam.VirtualCameraError as e:
            if "already running" in str(e):
                case.skipTest("a running copy of the app owns the webcam; stop it to run this test")
            raise


class TempHomeCase(unittest.TestCase):
    """Each test gets its own empty settings folder (A6700_WEBCAM_HOME) and a Config on it."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="a6700wc-test-")
        self._old = os.environ.get("A6700_WEBCAM_HOME")
        os.environ["A6700_WEBCAM_HOME"] = self.home
        self.cfg = Config(Path(self.home) / "config.ini")
        self.logs: list[str] = []

    def log(self, msg):
        self.logs.append(msg)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("A6700_WEBCAM_HOME", None)
        else:
            os.environ["A6700_WEBCAM_HOME"] = self._old
        shutil.rmtree(self.home, ignore_errors=True)
