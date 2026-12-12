"""The a6700-webcam window (tkinter, ships with Python)."""
from __future__ import annotations

import base64
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import __version__, driver
from .config import Config
from .vcam import VirtualCameraError
from .webcam import SIZES, Webcam

PREVIEW_W, PREVIEW_H = 512, 288
COLORS = {"stopped": "#9a9a9a", "waiting": "#e0a020", "live": "#2fb34a", "error": "#d64040"}
SIZE_LABELS = {"1280x720": "720p HD (recommended)", "1024x576": "1024 x 576 (camera's own size)",
               "1920x1080": "1080p (upscaled)"}
QUALITY_LABELS = {"high": "High", "low": "Low (smoother on weak Wi-Fi)"}
MODES = {
    "direct": ("Straight to the camera",
               "Easiest. This PC connects to the camera with its Wi-Fi and Bluetooth. While the webcam is on, "
               "this PC's Wi-Fi is busy with the camera, so use a network cable if you need to stay online."),
    "router": ("Through my Wi-Fi network",
               "This PC stays online. The camera joins your Wi-Fi too. Needs a one-time setup on the camera "
               "(about 2 minutes)."),
}
CAMERA_STEPS = {
    "direct": [
        "Turn the camera on.",
        "Press MENU and go to  Network > Cnct./PC Remote > Smartphone Connection.",
        "Leave the camera on that screen (it shows a QR code).",
        "If Sony's phone app is connected to the camera, close it.",
        "The first time, Windows may ask to pair with the camera: choose Allow / Pair.",
    ],
    "router": [
        "Press MENU and go to  Network > Wi-Fi > Access Point Set.  Choose your Wi-Fi and enter its password "
        "(the same network this PC is on).",
        "Go to  Network > Network Option > Access Authen. Settings  and set Access Authen. to Off.",
        "Go to  Network > Cnct./PC Remote > PC Remote Function.  Set PC Remote to On, and "
        "PC Remote Cnct Method to Wi-Fi Access Point.",
        "In the same menu choose Pairing. The camera now waits for this PC.",
        "When you click Start webcam, the camera asks whether to pair with this PC: choose OK. "
        "You only do this once.",
    ],
}
README = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")


def make_icon(size=64, master=None):
    """A small camera icon drawn at runtime (no image files needed)."""
    import cv2
    import numpy as np

    s = size / 64
    img = np.zeros((size, size, 4), np.uint8)
    body = (40, 40, 44, 255)
    cv2.rectangle(img, (int(4 * s), int(18 * s)), (int(60 * s), int(54 * s)), body, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(10 * s), int(12 * s)), (int(26 * s), int(20 * s)), body, -1, cv2.LINE_AA)
    c = (int(36 * s), int(36 * s))
    cv2.circle(img, c, int(15 * s), (200, 200, 200, 255), -1, cv2.LINE_AA)
    cv2.circle(img, c, int(11 * s), (30, 30, 30, 255), -1, cv2.LINE_AA)
    cv2.circle(img, c, int(5 * s), (210, 120, 40, 255), -1, cv2.LINE_AA)
    cv2.circle(img, (int(12 * s), int(26 * s)), max(1, int(3 * s)), (60, 160, 255, 255), -1, cv2.LINE_AA)
    ok, png = cv2.imencode(".png", img)
    return tk.PhotoImage(master=master, data=base64.b64encode(png.tobytes()))


class Guide(tk.Toplevel):
    """First-run setup guide: connection choice, camera steps, webcam install, done."""

    def __init__(self, app: "App", start_page: str = "mode"):
        super().__init__(app.root)
        self.app = app
        self.title("Set up your a6700 webcam")
        self.transient(app.root)
        self.resizable(False, False)
        self.geometry("+%d+%d" % (app.root.winfo_rootx() + 30, app.root.winfo_rooty() + 30))
        self.mode = tk.StringVar(value=app.link.get())
        self.start_now = tk.BooleanVar(value=True)
        self.body = ttk.Frame(self, padding=(24, 20, 24, 8), width=560, height=430)
        self.body.pack(fill="both", expand=True)
        self.body.pack_propagate(False)
        nav = ttk.Frame(self, padding=(24, 8, 24, 18))
        nav.pack(fill="x")
        self.back_btn = ttk.Button(nav, text="Back", command=self.back)
        self.back_btn.pack(side="left")
        self.next_btn = ttk.Button(nav, text="Next", style="Accent.TButton", command=self.next)
        self.next_btn.pack(side="right")
        ttk.Button(nav, text="Close", command=self.destroy).pack(side="right", padx=8)
        self.page = start_page
        self.render()
        self.grab_set()
        self.focus_set()

    def pages(self):
        p = ["mode", "camera"]
        if sys.platform == "win32" and not driver.is_installed():
            p.append("install")
        return p + ["done"]

    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def heading(self, text, sub=""):
        ttk.Label(self.body, text=text, font=("Segoe UI", 15, "bold")).pack(anchor="w")
        if sub:
            ttk.Label(self.body, text=sub, foreground="#555", wraplength=510, justify="left").pack(anchor="w", pady=(4, 12))

    def render(self):
        self.clear()
        pages = self.pages()
        if self.page not in pages:
            self.page = "done"
        getattr(self, "page_" + self.page)()
        i = pages.index(self.page)
        self.back_btn.configure(state="normal" if i > 0 else "disabled")
        self.next_btn.configure(text={"done": "Finish", "install": "Skip"}.get(self.page, "Next"))

    def page_mode(self):
        self.heading("Welcome!", "Let's turn your Sony a6700 into a wireless webcam. "
                     "First, how should this PC connect to the camera?")
        for key, (title, desc) in MODES.items():
            card = ttk.Frame(self.body, padding=10, relief="groove", borderwidth=1)
            card.pack(fill="x", pady=6)
            ttk.Radiobutton(card, text=title, value=key, variable=self.mode, style="Card.TRadiobutton").pack(anchor="w")
            ttk.Label(card, text=desc, foreground="#555", wraplength=470, justify="left").pack(anchor="w", padx=(24, 0))
            for w in (card,) + tuple(card.winfo_children()):
                w.bind("<Button-1>", lambda e, k=key: self.mode.set(k))
        ttk.Label(self.body, text="Not sure? Laptops usually want \"Through my Wi-Fi network\".", foreground="#777").pack(
            anchor="w", pady=(10, 0))

    def page_camera(self):
        mode = self.mode.get()
        self.heading("Get the camera ready",
                     "Do this on the camera:" if mode == "direct" else "One-time setup on the camera:")
        for n, step in enumerate(CAMERA_STEPS[mode], 1):
            row = ttk.Frame(self.body)
            row.pack(fill="x", pady=4)
            ttk.Label(row, text=str(n), width=3, font=("Segoe UI", 11, "bold"), foreground="#1f6fd1").pack(side="left",
                                                                                                         anchor="n")
            ttk.Label(row, text=step, wraplength=470, justify="left").pack(side="left", anchor="w")
        if mode == "router":
            ttk.Label(self.body, text="After this, just turn the camera on with PC Remote on.", foreground="#777").pack(
                anchor="w", pady=(10, 0))

    def page_install(self):
        self.heading("Add the webcam to Windows",
                     "This adds a camera called \"%s\" that Zoom, Teams, Meet and other apps can use. "
                     "Windows asks for permission once." % driver.CAMERA_NAME)
        self.install_btn = ttk.Button(self.body, text="Add webcam", style="Accent.TButton", command=self.install)
        self.install_btn.pack(anchor="w", pady=8)
        self.install_msg = ttk.Label(self.body, text="", wraplength=510, justify="left")
        self.install_msg.pack(anchor="w")

    def install(self):
        self.install_btn.configure(state="disabled")
        self.install_msg.configure(text="Waiting for Windows permission...", foreground="#555")

        def work():
            try:
                ok, err = driver.install(), ""
            except Exception as e:
                ok, err = False, str(e)
            self.app.post(lambda: self.installed(ok, err))

        threading.Thread(target=work, daemon=True).start()

    def installed(self, ok, err):
        if not self.winfo_exists():
            return
        self.app.refresh_banner()
        if ok:
            self.page = "done"
            self.render()
        else:
            self.install_btn.configure(state="normal")
            self.install_msg.configure(foreground="#b03030",
                                       text=(err or "It was cancelled or didn't work.") + " You can try again, or "
                                       "skip: the app then uses the OBS Virtual Camera if OBS is installed.")

    def page_done(self):
        self.heading("All set!", "")
        ttk.Label(self.body, text="1.  Click Start webcam.\n\n2.  In Zoom, Teams, Meet or any video app, choose "
                  "\"%s\" as your camera." % driver.CAMERA_NAME, wraplength=510, justify="left",
                  font=("Segoe UI", 11)).pack(anchor="w", pady=(8, 16))
        ttk.Checkbutton(self.body, text="Start the webcam now", variable=self.start_now).pack(anchor="w")
        ttk.Label(self.body, text="You can open this guide again from the main window.", foreground="#777").pack(
            anchor="w", pady=(16, 0))

    def back(self):
        pages = self.pages()
        self.page = pages[max(0, pages.index(self.page) - 1)]
        self.render()

    def next(self):
        if self.page == "mode":
            self.app.link.set(self.mode.get())
            self.app.on_link()
        if self.page == "done":
            self.app.cfg.set_settings(onboarded="1")
            start = self.start_now.get()
            self.destroy()
            if start and not self.app.webcam:
                self.app.toggle()
            return
        pages = self.pages()
        self.page = pages[pages.index(self.page) + 1]
        self.render()


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = Config()
        s = self.cfg.settings()
        self.webcam: Webcam | None = None
        self.busy = False
        self.logq: queue.Queue[str] = queue.Queue()
        self.calls: queue.Queue = queue.Queue()  # work handed back to the UI thread by background threads

        root.title("Sony a6700 Webcam")
        root.minsize(560, 1)  # height follows the content (the preview is optional)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        try:
            self.icon = make_icon(master=root)
            root.iconphoto(True, self.icon)
        except Exception:
            pass
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Big.TButton", font=("Segoe UI", 12, "bold"), padding=(22, 9))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), padding=(14, 5))
        style.configure("Card.TRadiobutton", font=("Segoe UI", 11, "bold"))
        style.configure("Status.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Link.TLabel", foreground="#1f6fd1")

        # status
        top = ttk.Frame(root)
        top.pack(fill="x", padx=14, pady=(12, 2))
        self.dot = tk.Canvas(top, width=18, height=18, highlightthickness=0)
        self.dot_id = self.dot.create_oval(2, 2, 16, 16, fill=COLORS["stopped"], outline="")
        self.dot.pack(side="left")
        self.status = ttk.Label(top, text="Stopped", style="Status.TLabel")
        self.status.pack(side="left", padx=8)
        self.in_use = ttk.Label(top, text="", foreground="#2a7a3a")
        self.in_use.pack(side="right")
        self.hint = ttk.Label(root, text="", foreground="#9a5a00", wraplength=530, justify="left")
        self.hint.pack(fill="x", padx=14)

        # preview: off by default (the video app shows a self-view anyway); drawn only while it is visible
        self.show_preview = tk.BooleanVar(value=s.get("preview", "0") == "1")
        self.preview = tk.Label(root, bg="#181818", width=PREVIEW_W, height=PREVIEW_H)
        self._blank = tk.PhotoImage(master=root, width=PREVIEW_W, height=PREVIEW_H)
        self._pv = tk.PhotoImage(master=root, width=PREVIEW_W, height=PREVIEW_H)
        self.preview.configure(image=self._blank)
        self._img = None

        self.banner = ttk.Frame(root)
        ttk.Label(self.banner, text="The \"%s\" camera isn't added to Windows yet." % driver.CAMERA_NAME,
                  foreground="#9a5a00").pack(side="left")
        self.install_btn = ttk.Button(self.banner, text="Add it", command=self.install_driver)
        self.install_btn.pack(side="right")

        # connection
        conn = self.conn = ttk.Frame(root)
        conn.pack(fill="x", padx=14, pady=(10, 0))
        ttk.Label(conn, text="Connect:", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.link = tk.StringVar(value=s.get("link", "direct"))
        self.link_radios = []
        for key in MODES:
            rb = ttk.Radiobutton(conn, text=MODES[key][0], value=key, variable=self.link, command=self.on_link)
            rb.pack(side="left", padx=(10, 0))
            self.link_radios.append(rb)
        steps = ttk.Label(conn, text="Camera steps", style="Link.TLabel", cursor="hand2")
        steps.pack(side="right")
        steps.bind("<Button-1>", lambda e: self.open_guide("camera"))

        # main buttons
        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=14, pady=12)
        self.start_btn = ttk.Button(bar, text="Start webcam", style="Big.TButton", command=self.toggle)
        self.start_btn.pack(side="left")
        self.preview_btn = ttk.Button(bar, command=self.toggle_preview)
        self.preview_btn.pack(side="left", padx=8)
        ttk.Button(bar, text="Help", command=self.open_help).pack(side="right")
        ttk.Button(bar, text="Setup guide", command=lambda: self.open_guide("mode")).pack(side="right", padx=6)

        # advanced (collapsed)
        self.adv_toggle = ttk.Label(root, text="▸ Advanced", style="Link.TLabel", cursor="hand2")
        self.adv_toggle.pack(anchor="w", padx=14)
        self.adv_toggle.bind("<Button-1>", lambda e: self.toggle_advanced())
        self.adv = ttk.Frame(root, padding=(14, 4, 14, 4))
        self.size = tk.StringVar(value=SIZE_LABELS.get(s.get("size", SIZES[0]), SIZE_LABELS[SIZES[0]]))
        self.quality = tk.StringVar(value=QUALITY_LABELS.get(s.get("quality", "high")))
        ttk.Label(self.adv, text="Webcam resolution").grid(row=0, column=0, sticky="w", pady=3)
        self.size_box = ttk.Combobox(self.adv, textvariable=self.size, values=[SIZE_LABELS[k] for k in SIZES],
                                     state="readonly", width=30)
        self.size_box.grid(row=0, column=1, sticky="w", padx=8)
        self.size_box.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
        ttk.Label(self.adv, text="Picture quality").grid(row=1, column=0, sticky="w", pady=3)
        self.quality_box = ttk.Combobox(self.adv, textvariable=self.quality, values=list(QUALITY_LABELS.values()),
                                        state="readonly", width=30)
        self.quality_box.grid(row=1, column=1, sticky="w", padx=8)
        self.quality_box.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
        self.autostart = tk.BooleanVar(value=s.get("autostart", "0") == "1")
        ttk.Checkbutton(self.adv, text="Start the webcam when this window opens", variable=self.autostart,
                        command=self.save_settings).grid(row=2, column=0, columnspan=2, sticky="w", pady=3)
        btns = ttk.Frame(self.adv)
        btns.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Button(btns, text="Forget saved camera", command=self.forget).pack(side="left")
        ttk.Button(btns, text="Show log", command=self.toggle_log).pack(side="left", padx=6)
        self.log_frame = ttk.Frame(self.adv)
        self.log_text = tk.Text(self.log_frame, height=8, width=70, font=("Consolas", 9), wrap="word", state="disabled")
        sb = ttk.Scrollbar(self.log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        ttk.Label(root, text="In your video app, choose the camera \"%s\".   v%s" % (driver.CAMERA_NAME, __version__),
                  foreground="#777").pack(side="bottom", pady=(0, 10))

        self.apply_preview()
        self.refresh_banner()
        self.tick()
        if s.get("onboarded") != "1":
            root.after(400, lambda: self.open_guide("mode"))
        elif self.autostart.get():
            root.after(300, self.toggle)

    # ---- helpers
    def post(self, fn) -> None:
        """Run fn on the UI thread (safe to call from any thread; Tk itself is not)."""
        self.calls.put(fn)

    def log(self, msg: str) -> None:  # called from any thread
        self.logq.put(time.strftime("%H:%M:%S ") + msg)

    def size_value(self):
        return next((k for k, v in SIZE_LABELS.items() if v == self.size.get()), SIZES[0])

    def quality_value(self):
        return next((k for k, v in QUALITY_LABELS.items() if v == self.quality.get()), "high")

    def save_settings(self):
        self.cfg.set_settings(link=self.link.get(), size=self.size_value(), quality=self.quality_value(),
                              autostart="1" if self.autostart.get() else "0",
                              preview="1" if self.show_preview.get() else "0")

    def toggle_preview(self):
        self.show_preview.set(not self.show_preview.get())
        self.apply_preview()
        self.save_settings()

    def apply_preview(self):
        if self.show_preview.get():
            self.preview.pack(padx=14, pady=(6, 0), after=self.hint)
            self.preview_btn.configure(text="Hide preview")
        else:
            self.preview.pack_forget()
            self.preview_btn.configure(text="Show preview")

    def preview_visible(self) -> bool:
        """Draw only when someone can see it: preview on, window neither minimized nor hidden."""
        return bool(self.show_preview.get() and self.root.state() == "normal" and self.root.winfo_viewable())

    def on_link(self):
        self.save_settings()

    def refresh_banner(self):
        if sys.platform == "win32" and not driver.is_installed():
            self.banner.pack(fill="x", padx=14, pady=(6, 0), before=self.conn)
        else:
            self.banner.pack_forget()

    def set_running(self, running: bool):
        state = "disabled" if running else "readonly"
        self.size_box.configure(state=state)
        self.quality_box.configure(state=state)
        for rb in self.link_radios:
            rb.configure(state="disabled" if running else "normal")

    def open_guide(self, page):
        if self.webcam and page == "mode":
            messagebox.showinfo("Setup guide", "Stop the webcam first to change how it connects.")
            return
        Guide(self, page)

    def toggle_advanced(self):
        if self.adv.winfo_ismapped():
            self.adv.pack_forget()
            self.adv_toggle.configure(text="▸ Advanced")
        else:
            self.adv.pack(fill="x", after=self.adv_toggle)
            self.adv_toggle.configure(text="▾ Advanced")

    # ---- actions
    def toggle(self):
        if self.busy:
            return
        if self.webcam:
            self.busy = True
            self.start_btn.configure(text="Stopping...", state="disabled")
            wc, self.webcam = self.webcam, None
            threading.Thread(target=self._stop_bg, args=(wc,), daemon=True).start()
            return
        self.save_settings()
        wc = Webcam(link=self.link.get(), size=self.size_value(), quality=self.quality_value(), config=self.cfg,
                    log=self.log)
        try:
            wc.open_output()
        except VirtualCameraError as e:
            self.log("No virtual webcam: %s" % e)
            if messagebox.askyesno("Add the webcam first",
                                   "The \"%s\" camera isn't added to Windows yet.\n\nAdd it now? "
                                   "Windows will ask for permission once." % driver.CAMERA_NAME):
                self.install_driver(then_start=True)
            return
        wc.start()
        self.webcam = wc
        self.set_running(True)
        self.start_btn.configure(text="Stop webcam")

    def _stop_bg(self, wc):
        wc.stop()
        self.post(self._stopped)

    def _stopped(self):
        self.busy = False
        self.set_running(False)
        self.start_btn.configure(text="Start webcam", state="normal")

    def install_driver(self, then_start=False):
        self.install_btn.configure(state="disabled", text="Adding...")

        def work():
            try:
                ok, err = driver.install(), ""
            except Exception as e:
                ok, err = False, str(e)
            self.post(lambda: self._installed(ok, err, then_start))

        threading.Thread(target=work, daemon=True).start()

    def _installed(self, ok, err, then_start):
        self.install_btn.configure(state="normal", text="Add it")
        self.refresh_banner()
        if ok:
            self.log("Added the '%s' camera to Windows" % driver.CAMERA_NAME)
            if then_start:
                self.toggle()
            else:
                messagebox.showinfo("Done", "\"%s\" is added. If your video app was open, restart it." % driver.CAMERA_NAME)
        else:
            messagebox.showerror("Couldn't add the webcam", err or "It was cancelled or didn't work.")

    def forget(self):
        if messagebox.askyesno("Forget camera", "Forget the saved camera? Next time the app looks for a camera again."):
            self.cfg.forget_camera()
            self.log("Forgot the saved camera")

    def open_help(self):
        try:
            os.startfile(README)
        except OSError:
            messagebox.showinfo("Help", README)

    def toggle_log(self):
        if self.log_frame.winfo_ismapped():
            self.log_frame.grid_forget()
        else:
            self.log_frame.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=(6, 0))

    def on_close(self):
        if self.webcam:
            choice = CloseDialog(self.root).result
            if choice == "minimize":
                self.root.iconify()
                return
            if choice != "stop":
                return
            self.status.configure(text="Stopping...")
            self.root.update()
            self.webcam.stop()
        self.save_settings()
        self.root.destroy()

    # ---- periodic refresh (10 times a second)
    def tick(self):
        while True:
            try:
                fn = self.calls.get_nowait()
            except queue.Empty:
                break
            fn()
        while True:
            try:
                line = self.logq.get_nowait()
            except queue.Empty:
                break
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        wc = self.webcam
        if wc:
            state = wc.state
            if state == "live":
                self.status.configure(text="Live" + ("  ·  %.0f fps" % wc.fps if wc.fps else ""))
            else:
                self.status.configure(text=wc.status)
            self.hint.configure(text=wc.hint)
            self.dot.itemconfigure(self.dot_id, fill=COLORS.get(state, COLORS["waiting"]))
            self.in_use.configure(text="● In use by a video app" if wc.cam and wc.cam.backend == "softcam"
                                  and wc.in_use else "")
            if wc.preview is not None and self.preview_visible():
                self.show(wc.preview)
        else:
            if not self.busy:
                self.status.configure(text="Stopped")
                self.hint.configure(text="")
            self.dot.itemconfigure(self.dot_id, fill=COLORS["stopped"])
            self.in_use.configure(text="")
            if self._img is not None:
                self._img = None
                self.preview.configure(image=self._blank)
        self.root.after(100, self.tick)

    def show(self, frame):
        import cv2

        # Raw PPM into one reused image: about 6 ms per update, against about 40 ms for PNG (Tk's PNG decoder is slow).
        small = cv2.resize(frame, (PREVIEW_W, PREVIEW_H), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        self._pv.configure(data=b"P6 %d %d 255 " % (PREVIEW_W, PREVIEW_H) + rgb.tobytes(), format="PPM")
        if self._img is not self._pv:
            self._img = self._pv
            self.preview.configure(image=self._pv)


class CloseDialog(tk.Toplevel):
    """Asks what to do when the window is closed while the webcam is on. result: 'stop', 'minimize' or None."""

    def __init__(self, parent):
        super().__init__(parent)
        self.result = None
        self.title("The webcam is on")
        self.transient(parent)
        self.resizable(False, False)
        f = ttk.Frame(self, padding=18)
        f.pack()
        ttk.Label(f, text="The webcam is still on. Closing the window turns it off.", wraplength=360).pack(anchor="w")
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(14, 0))
        ttk.Button(b, text="Keep it on (minimize)", command=lambda: self.done("minimize")).pack(side="left")
        ttk.Button(b, text="Turn off and close", command=lambda: self.done("stop")).pack(side="left", padx=8)
        ttk.Button(b, text="Cancel", command=lambda: self.done(None)).pack(side="right")
        self.geometry("+%d+%d" % (parent.winfo_rootx() + 60, parent.winfo_rooty() + 120))
        self.grab_set()
        self.wait_window()

    def done(self, value):
        self.result = value
        self.destroy()


def main():
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI screens
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("a6700webcam.app")  # own taskbar icon
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
