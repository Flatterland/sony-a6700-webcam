"""Bluetooth LE side of Sony's "Ctrl w/ Smartphone" connection: find the camera, ask it to start its Wi-Fi,
and read back the Wi-Fi Direct network name and password (the same steps Sony's Monitor & Control app uses)."""
import asyncio
from dataclasses import dataclass

SONY_COMPANY_ID = 0x012D
REGISTER = bytes([0x06, 0x08, 0x01, 0x00, 0x00, 0x00, 0x00])  # EE01: register this device
WIFI_ON = bytes([0x01])  # CC08: start Wi-Fi


class CameraNotFound(RuntimeError):
    """No matching camera is advertising over Bluetooth."""


@dataclass
class CameraWifi:
    address: str   # Bluetooth address
    ssid: str      # e.g. DIRECT-xxxx:ILCE-6700
    password: str


@dataclass
class FoundCamera:
    address: str
    name: str
    rssi: int


def _char(client, short):
    short = short.lower()
    for svc in client.services:
        for ch in svc.characteristics:
            if ch.uuid.lower().startswith(short):
                return ch
    return None


def _text(raw) -> str:
    # CC06/CC07 start with a 3-byte header before the ASCII text. Its length byte can itself be printable
    # (e.g. 0x24 '$' for a 36-character password), so drop the header whenever it holds a non-text byte.
    data = bytes(raw)
    if len(data) > 3 and any(b < 0x20 or b > 0x7E for b in data[:3]):
        data = data[3:]
    return "".join(c for c in data.decode("ascii", "replace") if " " <= c <= "~").strip()


async def _scan(seconds):
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    cams = []
    for addr, (dev, adv) in found.items():
        if SONY_COMPANY_ID in (adv.manufacturer_data or {}):
            cams.append(FoundCamera(addr, adv.local_name or dev.name or "", adv.rssi or -999))
    return sorted(cams, key=lambda c: -c.rssi)


def scan(seconds: float = 8.0) -> list[FoundCamera]:
    """Sony cameras advertising over Bluetooth (the camera must be on its Ctrl w/ Smartphone screen)."""
    return asyncio.run(_scan(seconds))


async def _wake(address, model, wait, log):
    from bleak import BleakClient, BleakScanner

    if address:
        device = await BleakScanner.find_device_by_address(address, timeout=10)
    else:
        cams = [c for c in await _scan(10) if model.lower() in c.name.lower()]
        device = address = cams[0].address if cams else None  # remember the address for next time
    if not device:
        raise CameraNotFound("Waiting for the camera")
    log("Bluetooth: connecting to the camera")
    # Windows often fails the first GATT connection to a camera that just woke up ("The object has been closed",
    # "Not connected"); an immediate retry on the same device works, which is much faster than a full rescan.
    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            ssid, password = await _start_wifi(BleakClient, device, wait, log)
            break
        except NotSonyCamera:
            raise
        except Exception:
            if attempt == CONNECT_ATTEMPTS:
                raise
            await asyncio.sleep(RETRY_DELAY)
    if not ssid:
        raise RuntimeError("camera did not report its Wi-Fi network name")
    return CameraWifi(address, ssid, password)


CONNECT_ATTEMPTS = 3
RETRY_DELAY = 0.5


class NotSonyCamera(RuntimeError):
    """The device lacks Sony's Wi-Fi characteristics; retrying won't help."""


async def _start_wifi(BleakClient, device, wait, log):
    async with BleakClient(device, timeout=30) as client:
        try:
            await client.pair()
        except Exception:
            pass  # already bonded, or the camera does not ask for it
        ee01 = _char(client, "0000EE01")
        if ee01:
            await client.write_gatt_char(ee01, REGISTER, response=True)
            await asyncio.sleep(1.0)
        cc08 = _char(client, "0000CC08")
        if not cc08:
            raise NotSonyCamera("this camera does not offer Sony's Wi-Fi start characteristic (CC08)")
        await client.write_gatt_char(cc08, WIFI_ON, response=True)
        log("Bluetooth: camera is starting its Wi-Fi")
        await asyncio.sleep(wait)
        ssid = _text(await client.read_gatt_char(_char(client, "0000CC06")))
        password = _text(await client.read_gatt_char(_char(client, "0000CC07")))
    return ssid, password


def wake_camera_wifi(address: str | None = None, model: str = "ILCE-6700", wait: float = 5.0, log=print) -> CameraWifi:
    """Ask the camera over Bluetooth to start Wi-Fi; returns its network details."""
    return asyncio.run(_wake(address, model, wait, log))
