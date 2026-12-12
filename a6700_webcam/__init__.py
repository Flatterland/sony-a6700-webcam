"""Use a Sony a6700 as a wireless webcam on Windows.

Library use:
    from a6700_webcam import LiveView
    with LiveView() as lv:
        for jpeg in lv.jpegs():
            ...
"""
from .camera import LiveView
from .ptpip import CameraRefused, PtpIpCamera, PtpIpError

__version__ = "1.0.0"
__all__ = ["LiveView", "PtpIpCamera", "PtpIpError", "CameraRefused", "__version__"]
