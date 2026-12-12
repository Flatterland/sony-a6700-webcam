"""a6700-webcam: Sony a6700 as a wireless webcam.

    a6700-webcam ui              open the window (what a6700-webcam.bat does)
    a6700-webcam run [options]   start the webcam in this console; Ctrl+C stops it
    a6700-webcam install         install the "Sony a6700 Webcam" camera in Windows (one admin prompt)
    a6700-webcam uninstall       remove it again
    a6700-webcam check           check this PC: packages, Wi-Fi, Bluetooth, virtual camera
    a6700-webcam scan            list Sony cameras advertising over Bluetooth (direct mode)
    a6700-webcam find            list cameras on the local network (router mode)
    a6700-webcam forget          forget the saved camera (to switch to another camera)
"""
import argparse
import sys
import time

from . import __version__, driver
from .camera import _log as log
from .config import Config
from .vcam import VirtualCameraError
from .webcam import SIZES, Webcam


def cmd_run(a):
    cfg = Config()
    s = cfg.settings()
    link = a.link or s.get("link") or "direct"
    size = a.size or s.get("size") or SIZES[0]
    quality = a.quality or s.get("quality") or "high"
    cfg.set_settings(link=link)  # remembered, so the window and later runs use the same mode
    wc = Webcam(link=link, size=size, quality=quality, fps=a.fps, model=a.model, wifi_interface=a.wifi_interface,
                ip=a.ip, backend=a.backend, config=cfg)
    try:
        wc.open_output()
    except VirtualCameraError as e:
        sys.exit("No virtual webcam available (%s).\nRun 'a6700-webcam.bat install' to add the 'Sony a6700 Webcam' camera."
                 % e)
    log("Mode: %s" % ("router (camera and PC on the same network)" if link == "router"
                      else "direct (camera's own Wi-Fi, started over Bluetooth)"))
    log("Pick '%s' in your video app. Ctrl+C to stop." % wc.device)
    wc.start()
    try:
        if a.preview:
            import cv2

            while True:
                if wc.preview is not None:
                    cv2.imshow("a6700 webcam (q to quit)", wc.preview)
                if cv2.waitKey(30) & 0xFF == ord("q"):
                    break
        else:
            while True:
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        log("Stopping...")
        wc.stop()
        if a.preview:
            import cv2

            cv2.destroyAllWindows()
        log("Stopped.")


def cmd_install(a):
    if driver.is_installed():
        print("'%s' is already installed." % driver.CAMERA_NAME)
        return 0
    print("Installing the '%s' camera: Windows will ask for administrator permission..." % driver.CAMERA_NAME)
    ok = driver.install()
    print("Installed. It now appears in your video apps' camera list." if ok else "Install failed or was cancelled.")
    return 0 if ok else 1


def cmd_uninstall(a):
    print("Removing the '%s' camera: Windows will ask for administrator permission..." % driver.CAMERA_NAME)
    ok = driver.uninstall()
    print("Removed." if ok else "Removal failed or was cancelled.")
    return 0 if ok else 1


def cmd_check(a):
    ok = True

    def item(good, text, fix=""):
        nonlocal ok
        ok &= bool(good)
        print(("  [ok]   " if good else "  [FAIL] ") + text + ("" if good or not fix else "\n         -> " + fix))

    print("a6700-webcam %s, Python %s" % (__version__, sys.version.split()[0]))
    for mod, pip in (("cv2", "opencv-python"), ("numpy", "numpy"), ("bleak", "bleak"), ("pyvirtualcam", "pyvirtualcam")):
        try:
            __import__(mod)
            item(True, "Python package %s" % pip)
        except ImportError:
            item(False, "Python package %s" % pip, "run setup.bat (or: pip install %s)" % pip)
    item(driver.is_installed(), "'%s' camera installed" % driver.CAMERA_NAME, "run: a6700-webcam.bat install")
    from . import wifi

    ifs = wifi.interfaces()
    if ifs:
        item(True, "Wi-Fi adapter: %s" % ", ".join("%s (%s%s)" % (i["name"], i["state"], ", " + i["ssid"] if i["ssid"] else "")
                                                   for i in ifs))
        if any(i["state"].lower() == "connected" for i in ifs):
            print("         note: in direct mode that adapter moves to the camera's network while the webcam runs. "
                  "To stay online, use router mode.")
    else:
        print("  [--]   no Wi-Fi adapter: only router mode works on this PC")
    try:
        from . import ble

        cams = ble.scan(5)
        item(True, "Bluetooth works; Sony cameras seen: %s" % (", ".join("%s %s" % (c.name or "?", c.address) for c in cams)
                                                               or "none right now (fine if the camera is off)"))
    except Exception as e:
        print("  [--]   Bluetooth not available (%s): only router mode works on this PC" % e)
    saved = Config().camera()
    print("  saved camera: %s" % (saved.get("ssid") or saved.get("router_ip") or "none yet (found on first start)"))
    print("All good." if ok else "Fix the items marked FAIL, then run the check again.")
    return 0 if ok else 1


def cmd_scan(a):
    from . import ble

    print("Scanning for Sony cameras over Bluetooth (8 s)...")
    cams = ble.scan(8)
    for c in cams:
        print("  %-20s %s  signal %d dBm" % (c.name or "?", c.address, c.rssi))
    if not cams:
        print("  none found. On the camera open MENU > Network > Cnct./PC Remote > Smartphone Connection.")


def cmd_find(a):
    from . import discover

    print("This PC: %s. Looking for cameras on the network..." % (", ".join(discover.local_ipv4()) or "no network"))
    cams = discover.find_cameras()
    for ip, name in cams:
        print("  %-16s %s" % (ip, name))
    if not cams:
        print("  none found. Check the camera is in PC Remote over Wi-Fi Access Point and on the same network.")


def cmd_forget(a):
    cfg = Config()
    cfg.forget_camera()
    print("Forgot the saved camera (%s). The next start looks for a camera again." % cfg.path)


def cmd_ui(a):
    from .ui import main as ui_main

    return ui_main()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="a6700-webcam", description="Sony a6700 as a wireless webcam.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    run = sub.add_parser("run", help="start the webcam in this console")
    run.add_argument("--link", choices=("direct", "router"),
                     help="direct = camera's own Wi-Fi; router = camera and PC on the same router (remembered)")
    run.add_argument("--size", choices=SIZES, help="webcam size (default 1280x720; camera sends 1024x576)")
    run.add_argument("--fps", type=int, default=30, help="webcam frame rate (default 30)")
    run.add_argument("--quality", choices=("high", "low"), help="camera live view: high 1024x576, low 640x360")
    run.add_argument("--model", default="ILCE-6700", help="camera Bluetooth name (default ILCE-6700)")
    run.add_argument("--wifi-interface", help="direct mode: Wi-Fi adapter to use (default: the first one)")
    run.add_argument("--ip", help="advanced: camera reachable at this IP; skip discovery")
    run.add_argument("--backend", choices=("auto", "softcam", "pyvirtualcam"), default="auto",
                     help="virtual webcam: our 'Sony a6700 Webcam' (softcam) or pyvirtualcam/OBS; auto picks ours if installed")
    run.add_argument("--preview", action="store_true", help="also show a preview window")
    for name, text in (("ui", "open the window"), ("install", "install the 'Sony a6700 Webcam' camera (admin prompt)"),
                       ("uninstall", "remove the camera"), ("check", "check this PC is ready"),
                       ("scan", "list Sony cameras over Bluetooth"), ("find", "list cameras on the network"),
                       ("forget", "forget the saved camera")):
        sub.add_parser(name, help=text)
    a = ap.parse_args(argv)
    cmds = {"run": cmd_run, "ui": cmd_ui, "install": cmd_install, "uninstall": cmd_uninstall, "check": cmd_check,
            "scan": cmd_scan, "find": cmd_find, "forget": cmd_forget}
    return cmds[a.cmd or "ui"](a)


if __name__ == "__main__":
    sys.exit(main())
