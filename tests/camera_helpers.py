"""Helpers that drive LiveView against the simulated camera."""
from unittest import mock

from fakecam import FakeCamera
from util import wait_for

from a6700_webcam import camera
from a6700_webcam.camera import LiveView


def refused_logs(case, link, refusals=3):
    """Run LiveView against a camera that refuses, long enough for several retries; return the log lines."""
    logs = []
    with FakeCamera(refuse=True) as fc, \
            mock.patch.object(camera.LiveView, "_pause", lambda self, s: self._stop.wait(0.05)):
        lv = LiveView(link=link, ip="127.0.0.1", port=fc.port, config=case.cfg, log=logs.append)
        lv.start()
        try:
            wait_for(lambda: len(fc.clients) >= refusals)
        finally:
            lv.close()
    return logs
