"""UI tests: the window and setup guide, driven programmatically."""
import tkinter as tk
import unittest
from unittest import mock

import numpy as np

from util import TempHomeCase

from a6700_webcam import driver, ui
from a6700_webcam.config import Config
from a6700_webcam.vcam import VirtualCameraError


class FakeWebcam:
    def __init__(self, **kw):
        self.kw = kw
        self.state, self.status, self.hint, self.fps = "live", "Live", "", 23.4
        self.preview = np.zeros((720, 1280, 3), np.uint8)
        self.cam = mock.Mock(backend="softcam")
        self.in_use = True
        self.started = self.stopped = False

    def open_output(self):
        pass

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class UiCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        super().tearDown()

    def pump(self, ms=150):
        end = self.root.tk.call("clock", "milliseconds") + ms
        while self.root.tk.call("clock", "milliseconds") < end:
            self.root.update()

    def guides(self):
        return [w for w in self.root.winfo_children() if isinstance(w, ui.Guide)]


class GuideTests(UiCase):
    def test_guide_opens_on_first_run_only(self):
        ui.App(self.root)
        self.pump(600)
        self.assertEqual(len(self.guides()), 1)
        self.guides()[0].destroy()
        Config().set_settings(onboarded="1")
        root2 = tk.Tk()
        root2.withdraw()
        try:
            ui.App(root2)
            end = root2.tk.call("clock", "milliseconds") + 600
            while root2.tk.call("clock", "milliseconds") < end:
                root2.update()
            self.assertFalse([w for w in root2.winfo_children() if isinstance(w, ui.Guide)])
        finally:
            root2.destroy()

    def test_walkthrough_router_mode(self):
        with mock.patch.object(driver, "is_installed", return_value=False):
            app = ui.App(self.root)
            g = ui.Guide(app, "mode")
            self.assertEqual(str(g.back_btn.cget("state")), "disabled")
            g.mode.set("router")
            g.next()
            self.assertEqual(g.page, "camera")
            self.assertEqual(app.link.get(), "router")
            self.assertEqual(Config().settings()["link"], "router")
            g.next()
            self.assertEqual(g.page, "install")
            g.next()
            self.assertEqual((g.page, g.next_btn.cget("text")), ("done", "Finish"))
            g.start_now.set(False)
            g.next()
        self.assertEqual(Config().settings()["onboarded"], "1")
        self.assertIsNone(app.webcam)

    def test_install_page_hidden_when_installed(self):
        with mock.patch.object(driver, "is_installed", return_value=True):
            app = ui.App(self.root)
            g = ui.Guide(app, "camera")
            g.next()
            self.assertEqual(g.page, "done")

    def test_back_navigation(self):
        app = ui.App(self.root)
        g = ui.Guide(app, "camera")
        g.back()
        self.assertEqual(g.page, "mode")

    def test_install_success_moves_to_done(self):
        with mock.patch.object(driver, "is_installed", return_value=False):
            app = ui.App(self.root)
            g = ui.Guide(app, "install")
        with mock.patch.object(driver, "install", return_value=True), \
                mock.patch.object(driver, "is_installed", return_value=True):
            g.install()
            self.pump(500)
            self.assertEqual(g.page, "done")

    def test_install_failure_shows_message(self):
        with mock.patch.object(driver, "is_installed", return_value=False):
            app = ui.App(self.root)
            g = ui.Guide(app, "install")
            with mock.patch.object(driver, "install", return_value=False):
                g.install()
                self.pump(500)
            self.assertEqual(g.page, "install")
            self.assertIn("cancelled", g.install_msg.cget("text"))

    def test_finish_can_start_webcam(self):
        Config().set_settings(onboarded="1")
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            g = ui.Guide(app, "done")
            g.next()
            self.assertTrue(app.webcam.started)


class MainWindowTests(UiCase):
    def setUp(self):
        super().setUp()
        Config().set_settings(onboarded="1")

    def test_settings_labels_roundtrip(self):
        app = ui.App(self.root)
        app.size.set(ui.SIZE_LABELS["1920x1080"])
        app.quality.set(ui.QUALITY_LABELS["low"])
        app.save_settings()
        s = Config().settings()
        self.assertEqual((s["size"], s["quality"]), ("1920x1080", "low"))
        app2 = ui.App(tk.Toplevel(self.root))
        self.assertEqual((app2.size_value(), app2.quality_value()), ("1920x1080", "low"))

    def test_start_stop_and_status(self):
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            wc = app.webcam
            self.assertTrue(wc.started)
            self.assertEqual(wc.kw["size"], "1280x720")
            self.pump(300)
            self.assertIn("Live", app.status.cget("text"))
            self.assertIn("23 fps", app.status.cget("text"))
            self.assertIn("In use", app.in_use.cget("text"))
            self.assertEqual(str(app.size_box.cget("state")), "disabled")  # locked while running
            app.toggle()
            self.pump(400)
            self.assertTrue(wc.stopped)
            self.assertIsNone(app.webcam)
            self.assertEqual(app.status.cget("text"), "Stopped")
            self.assertEqual(str(app.start_btn.cget("state")), "normal")

    def test_waiting_shows_hint(self):
        class Waiting(FakeWebcam):
            def __init__(self, **kw):
                super().__init__(**kw)
                self.state, self.status, self.hint = "waiting", "Looking for your camera...", "Open Ctrl w/ Smartphone"
        with mock.patch.object(ui, "Webcam", Waiting):
            app = ui.App(self.root)
            app.toggle()
            self.pump(300)
            self.assertEqual(app.status.cget("text"), "Looking for your camera...")
            self.assertEqual(app.hint.cget("text"), "Open Ctrl w/ Smartphone")

    def test_no_virtual_camera_offers_install(self):
        class NoOutput(FakeWebcam):
            def open_output(self):
                raise VirtualCameraError("not installed")
        with mock.patch.object(ui, "Webcam", NoOutput), \
                mock.patch.object(ui.messagebox, "askyesno", return_value=False) as ask:
            app = ui.App(self.root)
            app.toggle()
        ask.assert_called_once()
        self.assertIsNone(app.webcam)

    def test_close_while_running_minimize(self):
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            with mock.patch.object(ui, "CloseDialog", return_value=mock.Mock(result="minimize")):
                app.on_close()
            self.assertTrue(self.root.winfo_exists())
            self.assertFalse(app.webcam.stopped)

    def test_close_while_running_stop(self):
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            wc = app.webcam
            with mock.patch.object(ui, "CloseDialog", return_value=mock.Mock(result="stop")):
                app.on_close()
        self.assertTrue(wc.stopped)

    def test_close_cancel(self):
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            with mock.patch.object(ui, "CloseDialog", return_value=mock.Mock(result=None)):
                app.on_close()
            self.assertTrue(self.root.winfo_exists())

    def test_advanced_and_log(self):
        app = ui.App(self.root)
        self.root.deiconify()
        app.toggle_advanced()
        self.pump()
        self.assertTrue(app.adv.winfo_ismapped())
        app.log("hello from test")
        app.toggle_log()
        self.pump(300)
        self.assertIn("hello from test", app.log_text.get("1.0", "end"))
        app.toggle_advanced()
        self.pump()
        self.assertFalse(app.adv.winfo_ismapped())

    def test_banner_follows_install_state(self):
        self.root.deiconify()
        with mock.patch.object(driver, "is_installed", return_value=False):
            app = ui.App(self.root)
            self.pump()
            self.assertTrue(app.banner.winfo_ismapped())
        with mock.patch.object(driver, "is_installed", return_value=True):
            app.refresh_banner()
            self.pump()
            self.assertFalse(app.banner.winfo_ismapped())

    def test_guide_blocked_while_running(self):
        with mock.patch.object(ui, "Webcam", FakeWebcam), \
                mock.patch.object(ui.messagebox, "showinfo") as info:
            app = ui.App(self.root)
            app.toggle()
            app.open_guide("mode")
        info.assert_called_once()
        self.assertFalse(self.guides())

    # ---- preview: off by default, cheap to draw, never drawn when nobody can see it
    def test_preview_off_by_default_and_not_drawn(self):
        self.root.deiconify()
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            with mock.patch.object(app, "show") as show:
                self.pump(400)
            show.assert_not_called()
        self.assertFalse(app.preview.winfo_ismapped())
        self.assertEqual(app.preview_btn.cget("text"), "Show preview")
        self.assertIn("Live", app.status.cget("text"))  # the webcam itself runs as usual

    def test_preview_toggle_shows_draws_and_is_remembered(self):
        self.root.deiconify()
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle_preview()
            self.pump()
            self.assertTrue(app.preview.winfo_ismapped())
            self.assertEqual(app.preview_btn.cget("text"), "Hide preview")
            self.assertEqual(Config().settings()["preview"], "1")
            app.toggle()
            with mock.patch.object(app, "show", wraps=app.show) as show:
                self.pump(400)
            self.assertGreater(show.call_count, 1)
        app2 = ui.App(tk.Toplevel(self.root))
        self.assertTrue(app2.show_preview.get())
        app.toggle_preview()
        self.assertEqual(Config().settings()["preview"], "0")

    def test_preview_paused_when_minimized(self):
        Config().set_settings(preview="1")
        self.root.deiconify()
        with mock.patch.object(ui, "Webcam", FakeWebcam):
            app = ui.App(self.root)
            app.toggle()
            self.root.iconify()
            self.pump(100)
            with mock.patch.object(app, "show") as show:
                self.pump(400)
            show.assert_not_called()
            self.root.deiconify()
            self.pump(100)
            with mock.patch.object(app, "show") as show:
                self.pump(400)
            self.assertGreater(show.call_count, 0)

    def test_preview_pixels_are_right(self):
        """The fast PPM path must show the frame's real colours (BGR in, RGB on screen)."""
        app = ui.App(self.root)
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[:, :640] = (0, 0, 255)   # red (BGR)
        frame[:, 640:] = (255, 0, 0)   # blue (BGR)
        app.show(frame)
        self.assertEqual(tuple(app._pv.get(10, 10)), (255, 0, 0))
        self.assertEqual(tuple(app._pv.get(500, 280)), (0, 0, 255))
        self.assertEqual(str(app.preview.cget("image")), str(app._pv))

    def test_preview_draw_budget(self):
        import time
        app = ui.App(self.root)
        frame = np.random.randint(0, 255, (720, 1280, 3), np.uint8)
        app.show(frame)
        t = time.perf_counter()
        for _ in range(30):
            app.show(frame)
        per = (time.perf_counter() - t) / 30
        self.assertLess(per, 0.015, "preview update %.1f ms" % (per * 1000))

    def test_icon(self):
        img = ui.make_icon(32)
        self.assertEqual((img.width(), img.height()), (32, 32))


if __name__ == "__main__":
    unittest.main()
