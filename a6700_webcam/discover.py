"""Find a Sony camera on the local network (router / access point mode).

First asks over SSDP (UPnP discovery) and reads each answering device's description for a Sony camera.
If nothing answers (some firewalls drop the replies), it checks the local /24 subnets for the PTP/IP port 15740.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .ptpip import PTPIP_PORT

SSDP_ADDR = ("239.255.255.250", 1900)


def local_ipv4() -> list[str]:
    """This PC's private IPv4 addresses (skipping link-local and loopback)."""
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addrs.add(info[4][0])
    except socket.gaierror:
        pass
    try:  # the address used for the default route
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        addrs.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    out = []
    for a in addrs:
        ip = ipaddress.IPv4Address(a)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            out.append(a)
    return sorted(out)


def port_open(ip: str, port: int = PTPIP_PORT, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _describe(location: str):
    try:
        with urllib.request.urlopen(location, timeout=2) as r:
            xml = r.read(65536).decode("utf-8", "replace")
    except Exception:
        return None
    if "sony" not in xml.lower():
        return None
    m = re.search(r"<friendlyName>([^<]*)</friendlyName>", xml) or re.search(r"<modelName>([^<]*)</modelName>", xml)
    return m.group(1).strip() if m else "Sony camera"


def ssdp_search(timeout: float = 3.0) -> list[tuple[str, str]]:
    """[(ip, name)] of Sony devices answering an SSDP search."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           "ST: ssdp:all\r\n\r\n").encode()
    locations = {}
    socks = []
    for local in local_ipv4() or ["0.0.0.0"]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.bind((local, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local))
            s.settimeout(0.3)
            s.sendto(msg, SSDP_ADDR)
            socks.append(s)
        except OSError:
            continue
    import time

    end = time.time() + timeout
    while time.time() < end and socks:
        for s in socks:
            try:
                data, (ip, _) = s.recvfrom(4096)
            except OSError:
                continue
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                locations.setdefault(m.group(1).decode(errors="replace"), ip)
    for s in socks:
        s.close()
    found = {}
    with ThreadPoolExecutor(16) as ex:
        for (loc, ip), name in zip(locations.items(), ex.map(_describe, locations)):
            if name and ip not in found:
                found[ip] = name
    return sorted(found.items())


def port_scan() -> list[str]:
    """IPs on this PC's /24 subnets with the PTP/IP port open."""
    hosts = []
    for local in local_ipv4():
        net = ipaddress.IPv4Network(local + "/24", strict=False)
        hosts += [str(h) for h in net.hosts() if str(h) != local]
    with ThreadPoolExecutor(128) as ex:
        return [h for h, ok in zip(hosts, ex.map(port_open, hosts)) if ok]


def find_cameras(log=print) -> list[tuple[str, str]]:
    """[(ip, name)] of cameras with PTP/IP reachable, SSDP results first."""
    cams = [(ip, name) for ip, name in ssdp_search() if port_open(ip)]
    if cams:
        return cams
    return [(ip, "PTP/IP device") for ip in port_scan()]
