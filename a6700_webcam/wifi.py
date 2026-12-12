"""Join the camera's Wi-Fi Direct network with the PC's Wi-Fi adapter (Windows, via netsh)."""
import os
import subprocess
import tempfile
import time
from xml.sax.saxutils import escape


def _netsh(*args) -> str:
    r = subprocess.run(["netsh", "wlan", *args], capture_output=True, text=True, errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout + r.stderr


def interfaces() -> list[dict]:
    """[{'name':..., 'state':..., 'ssid':...}, ...] from `netsh wlan show interfaces`."""
    out, cur = [], None
    for line in _netsh("show", "interfaces").splitlines():
        key, sep, val = line.partition(":")
        if not sep:
            continue
        key, val = key.strip(), val.strip()
        if key == "Name":
            cur = {"name": val, "state": "", "ssid": ""}
            out.append(cur)
        elif cur is not None and key == "State":
            cur["state"] = val
        elif cur is not None and key == "SSID":
            cur["ssid"] = val
    return out


def default_interface() -> str:
    ifs = interfaces()
    if not ifs:
        raise RuntimeError("no Wi-Fi adapter found: this needs a PC with Wi-Fi (it joins the camera's own network)")
    return ifs[0]["name"]


def connected_ssid(interface: str) -> str | None:
    for i in interfaces():
        if i["name"] == interface:
            return i["ssid"] if i["state"].lower() == "connected" else None
    return None


def join(ssid: str, password: str, interface: str, log=print, timeout: float = 25.0) -> None:
    """Connect `interface` to the camera's network (adds a manual-connect WPA2 profile the first time)."""
    if connected_ssid(interface) == ssid:
        return
    profile = """<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>{s}</name>
  <SSIDConfig><SSID><name>{s}</name></SSID></SSIDConfig>
  <connectionType>ESS</connectionType>
  <connectionMode>manual</connectionMode>
  <MSM><security>
    <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
    <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{p}</keyMaterial></sharedKey>
  </security></MSM>
</WLANProfile>""".format(s=escape(ssid), p=escape(password))
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(profile)
        _netsh("add", "profile", "filename=%s" % path, "interface=%s" % interface, "user=current")
    finally:
        os.remove(path)
    log("Wi-Fi: joining %s on '%s'" % (ssid, interface))
    out = _netsh("connect", "name=%s" % ssid, "interface=%s" % interface)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if connected_ssid(interface) == ssid:
            time.sleep(2.0)  # let DHCP finish
            return
        time.sleep(1.0)
    raise RuntimeError("could not join the camera's Wi-Fi %s (is Wi-Fi switched on?) %s" % (ssid, out.strip()))


def disconnect(interface: str) -> None:
    _netsh("disconnect", "interface=%s" % interface)
