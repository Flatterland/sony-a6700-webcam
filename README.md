# a6700-webcam

Use a **Sony a6700 as a wireless webcam** on Windows: no cable, no capture card, no Sony software and no OBS. The camera's live view comes over Wi-Fi and appears as a webcam called **Sony a6700 Webcam**. Zoom, Teams, Google Meet, Discord, OBS and browsers can all select it.

| | |
|---|---|
| Picture | 1024x576 from the camera, sent as 1280x720 by default |
| Frame rate | about 18 to 24 fps, depending on the scene and Wi-Fi conditions |
| Delay | about 0.1 to 0.2 s |
| Audio | none (use your PC's microphone) |

1024x576 is the most the a6700 sends over Wi-Fi: Sony's own Monitor & Control app gets the same stream. The camera does not offer H.264 or 1080p over Wi-Fi. For 1080p, use a USB cable and the camera's own *USB Streaming* mode.

## Two ways to connect

| | **Direct** | **Router** |
|---|---|---|
| How | The PC joins the camera's own Wi-Fi, started over Bluetooth | The camera and the PC are both on your home or office network |
| PC needs | Wi-Fi + Bluetooth | Any network connection (Wi-Fi or Ethernet) |
| PC stays online | Only over Ethernet or a second Wi-Fi adapter | Yes |
| Camera setup | None: just open *Smartphone Connection* | One-time Wi-Fi and pairing setup (below) |

Use **router** mode on laptops with a single Wi-Fi adapter, so you keep your internet during calls.

## What you need

- A Windows 10 or 11 PC. Direct mode also needs **Wi-Fi** and **Bluetooth**.
- [Python 3.10+](https://www.python.org/downloads/). When installing, tick *Add python.exe to PATH*.
- A Sony a6700 on firmware 2.00 or later.

## Setup (once)

1. Download or copy this folder anywhere.
2. Double-click **`setup.bat`**. It:
   - creates a private Python environment in `.venv`
   - installs four packages: bleak, numpy, opencv-python and pyvirtualcam
   - installs the **Sony a6700 Webcam** camera in Windows. Windows asks once for administrator permission: click **Yes**.
   - checks your PC

## Use

Double-click **`a6700-webcam.bat`**. The first time, a short **setup guide** walks you through it:

1. Pick how to connect.
2. Follow the camera steps for that choice.
3. Add the webcam to Windows.

After that, the window has:

- **Start webcam:** the dot turns orange while the app connects and green when live, and the preview shows what your video app receives.
  - The line under the status tells you what to do if the app is waiting, for example which camera menu to open.
  - "In use by a video app" appears once Zoom or Teams opens the camera.
- **Connect:** *Straight to the camera* (direct) or *Through my Wi-Fi network* (router). **Camera steps** shows the camera instructions again.
- **Advanced:**
  - webcam resolution: 720p (default), 1024x576 native, or 1080p
  - picture quality: *Low* is smoother on weak Wi-Fi
  - start automatically when the window opens
  - forget the saved camera
  - the log

If you close the window while the webcam is on, it asks whether to keep the webcam running (minimised) or turn it off.

In your video app, choose **Sony a6700 Webcam**. If the link drops, the app reconnects on its own, and your video app shows a "Sony a6700" card in the meantime instead of freezing. Your settings are remembered.

### Direct mode

On the camera, open **MENU > Network > Cnct./PC Remote > Smartphone Connection** and leave it on the waiting screen. If your phone's Sony app is connected, close it first. Then click **Start webcam**.

The first time, the app finds the camera over Bluetooth. Windows may ask you to pair: accept it. The app then reads the camera's Wi-Fi name and password and joins that network. All of this is saved, so later starts take about 10 seconds. When you stop, your Wi-Fi goes back to its usual network.

### Router mode

One-time camera setup (menu names as on firmware 2.00):

1. **MENU > Network > Wi-Fi > Access Point Set.**: join your Wi-Fi network. Use the same network as the PC; 2.4 or 5 GHz both work.
2. **MENU > Network > Network Option > Access Authen. Settings**: turn **Access Authen.** **Off**.
3. **MENU > Network > Cnct./PC Remote > PC Remote Function**:
   - set **PC Remote** to **On**
   - set **PC Remote Cnct Method** to **Wi-Fi Access Point**
   - choose **Pairing**. The camera now waits for a PC.
4. In the window, pick **Router** and click **Start webcam**. The app finds the camera on the network, and the camera asks whether to pair with this PC: choose **OK**.

After that, just turn on the camera with **PC Remote** on and click **Start webcam**.

## Command line

`a6700-webcam.bat` with arguments runs without the window:

```
a6700-webcam.bat run                    start in the console (Ctrl+C stops)
a6700-webcam.bat run --link router      ...in router mode (remembered)
a6700-webcam.bat run --size 1024x576 --quality low --preview
a6700-webcam.bat run --wifi-interface "Wi-Fi 2"   use a specific Wi-Fi adapter (direct mode)
a6700-webcam.bat check                  check this PC
a6700-webcam.bat scan                   list Sony cameras nearby over Bluetooth
a6700-webcam.bat find                   list cameras on the network
a6700-webcam.bat forget                 forget the saved camera (to switch to another camera)
a6700-webcam.bat install / uninstall    add or remove the Sony a6700 Webcam camera
```

Settings are stored in `%APPDATA%\a6700-webcam\config.ini`. That file holds the camera's Wi-Fi password, so keep it private.

## Uninstall

Run **`uninstall.bat`** to remove the camera from Windows (one administrator prompt), then delete this folder and `%APPDATA%\a6700-webcam`.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Sony a6700 Webcam" isn't in my video app | Click **Install camera** in the window, or run `a6700-webcam.bat install`. Then restart the video app. |
| Stuck on "waiting for the camera" (direct) | The camera must be on the *Smartphone Connection* screen. Turn Bluetooth on in Windows. |
| "camera refused the connection" | Another app (Sony's phone app, Imaging Edge) is connected. Close it, or re-open the camera's connection screen. |
| Router mode: "waiting for the camera on the network" | The camera must be on the same network with PC Remote On. Check with `a6700-webcam.bat find`. Guest networks and "AP isolation" block devices from seeing each other. |
| Router mode: refused every time | This PC isn't paired: choose **Pairing** on the camera again and accept the prompt. |
| Direct mode: joins Wi-Fi then times out | Click **Forget camera**, then start again. |
| Picture freezes now and then | Move the PC closer to the camera, or set **Camera quality** to *low*. |

The camera's battery drains faster with Wi-Fi on. For long calls, power it over USB-C.

## How it works

1. **Reaching the camera:**
   - **Direct:** over Bluetooth LE, the app asks the camera to turn on its Wi-Fi and reads the network name and password (the same steps Sony's phone app uses). Windows then joins the camera's `DIRECT-xxxx:ILCE-6700` network, where the camera is at `192.168.122.1`.
   - **Router:** the app finds the camera on the local network with SSDP, falling back to a port scan.
2. **PTP/IP (TCP 15740):** the app opens a Sony remote-control session, sets live-view quality to High, and keeps fetching the live-view JPEG.
3. **Virtual camera:** frames go to the *Sony a6700 Webcam* DirectShow camera, a renamed build of [Softcam](https://github.com/tshino/softcam) (MIT). If that isn't installed, the app falls back to pyvirtualcam, which uses the OBS Virtual Camera if OBS is installed.

## Using it as a library

```python
from a6700_webcam import LiveView
from a6700_webcam.vcam import Camera     # same interface as pyvirtualcam.Camera

with LiveView(link="router") as lv:      # or link="direct"
    for jpeg in lv.jpegs():               # newest live-view JPEG, 1024x576
        ...

with Camera(1280, 720, 30) as cam:       # "Sony a6700 Webcam", or pyvirtualcam elsewhere
    cam.send(frame_bgr)
    cam.sleep_until_next_frame()
```

`a6700_webcam.ptpip.PtpIpCamera` is the bare protocol client.

## Running the tests (maintainers)

```
python tests\run_tests.py              # everything (about 40 s)
python tests\run_tests.py --coverage   # plus line coverage per module
python tests\run_tests.py test_ui.py   # one file
```

The tests need no camera, no admin rights and no extra packages. A simulated camera (`tests/fakecam.py`) speaks the Sony PTP/IP protocol on localhost. Bluetooth, Wi-Fi and registry calls are mocked. The real Softcam DLL is loaded from `a6700_webcam/bin` without being registered. The suite covers the protocol, settings, both connection modes, reconnecting, the window and setup guide, one test per past bug, speed budgets, and packaging checks.

## Building the camera DLLs (maintainers)

`a6700_webcam/bin` holds prebuilt 64-bit and 32-bit DLLs. To rebuild them, run `native\build_softcam.ps1`. It needs git and Visual Studio 2022 with C++. It fetches Softcam v1.8.1, applies our name, CLSID and shared-memory names, and builds both DLLs.

## Other cameras

The connection steps are the same ones Sony's Monitor & Control and Creators' App use, so recent Sony bodies with *Smartphone Connection* (called *Ctrl w/ Smartphone* on older bodies) or PC Remote may work too. Use `--model` with their Bluetooth name, for example `--model ILCE-7M4`. Only the a6700 has been tested.

## Licences

This app is released under the MIT licence (see `LICENSE`). The camera DLLs are built from Softcam (MIT, © tshino); its licence is in `a6700_webcam/bin/SOFTCAM_LICENSE.txt`, and it uses Microsoft's DirectShow base classes (MIT).

Not affiliated with Sony. Use at your own risk.
