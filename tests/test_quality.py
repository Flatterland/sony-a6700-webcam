"""Performance budgets, static checks (syntax, unused imports, secrets in logs) and packaging checks."""
import ast
import fnmatch
import re
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from util import GUID, ROOT
from fakecam import FakeCamera

from a6700_webcam import ptpip
from a6700_webcam.webcam import fit

PKG = ROOT / "a6700_webcam"


class Performance(unittest.TestCase):
    def test_fit_budget(self):
        img = np.random.randint(0, 255, (576, 1024, 3), np.uint8)
        t = time.perf_counter()
        for _ in range(60):
            fit(img, 1280, 720)
        per = (time.perf_counter() - t) / 60
        self.assertLess(per, 0.008, "upscaling must leave headroom at 30 fps (%.1f ms)" % (per * 1000))

    def test_jpeg_decode_budget(self):
        from fakecam import make_jpeg
        jpg = np.frombuffer(make_jpeg(), np.uint8)
        t = time.perf_counter()
        for _ in range(60):
            cv2.imdecode(jpg, cv2.IMREAD_COLOR)
        per = (time.perf_counter() - t) / 60
        self.assertLess(per, 0.015, "decode %.1f ms" % (per * 1000))

    def test_preview_encode_budget(self):
        small = np.random.randint(0, 255, (288, 512, 3), np.uint8)
        t = time.perf_counter()
        for _ in range(30):
            cv2.imencode(".png", small, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        per = (time.perf_counter() - t) / 30
        self.assertLess(per, 0.02, "preview %.1f ms" % (per * 1000))

    def test_protocol_throughput(self):
        """The client side must not be the bottleneck: the camera gives about 24 fps."""
        with FakeCamera() as fc:
            with ptpip.PtpIpCamera("127.0.0.1", GUID, "pc", timeout=5, port=fc.port) as cam:
                t = time.perf_counter()
                for _ in range(60):
                    cam.liveview_jpeg()
                fps = 60 / (time.perf_counter() - t)
        self.assertGreater(fps, 100, "%.0f fps over loopback" % fps)


def py_files():
    return sorted(PKG.glob("*.py"))


class Static(unittest.TestCase):
    def test_all_modules_compile(self):
        for f in py_files():
            compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_no_unused_imports(self):
        problems = []
        for f in py_files():
            if f.name == "__init__.py":
                continue  # re-exports
            tree = ast.parse(f.read_text(encoding="utf-8"))
            imported = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for a in node.names:
                        name = (a.asname or a.name).split(".")[0]
                        if name != "annotations":
                            imported[name] = node.lineno
            used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            used |= {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
            for name, line in imported.items():
                if name not in used:
                    problems.append("%s:%d %s" % (f.name, line, name))
        self.assertEqual(problems, [])

    def test_no_bare_except(self):
        for f in py_files():
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ExceptHandler):
                    self.assertIsNotNone(node.type, "%s:%d bare except" % (f.name, node.lineno))

    def test_password_never_logged(self):
        """No log/print call may format a variable named like a password."""
        pat = re.compile(r"(log|print)\([^)]*password", re.I)
        for f in py_files():
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if pat.search(line) and "password" in line.split("%")[-1].lower():
                    self.fail("%s:%d may log a password: %s" % (f.name, i, line.strip()))

    def test_no_personal_data_in_source(self):
        """Nothing from this PC's saved settings (camera Wi-Fi name and password, Bluetooth address, camera address,
        PC name) may appear in any project file. The values are read at run time, so the test holds none itself."""
        import configparser
        import os
        path = Path(os.environ.get("APPDATA", "")) / "a6700-webcam" / "config.ini"
        if not path.exists():
            self.skipTest("no saved settings on this PC to compare against")
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(path, encoding="utf-8")
        private = {"camera " + k: cp.get("camera", k, fallback="") for k in ("ssid", "password", "ble_address", "router_ip")}
        private["PC name"] = cp.get("identity", "name", fallback="")
        private = {k: v for k, v in private.items() if len(v) >= 4}
        skip = (".venv", "egg-info", "softcam-src", "__pycache__")
        for f in ROOT.rglob("*"):
            if not f.is_file() or f.suffix.lower() == ".dll" or any(s in f.as_posix() for s in skip):
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            for what, value in private.items():
                self.assertNotIn(value, text, "the saved %s appears in %s" % (what, f.relative_to(ROOT)))


class Packaging(unittest.TestCase):
    def test_package_data_globs_match_files(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        globs = re.findall(r'"(bin/[^"]+)"', text)
        self.assertTrue(globs)
        files = [p.relative_to(PKG).as_posix() for p in PKG.rglob("*") if p.is_file()]
        for g in globs:
            self.assertTrue(fnmatch.filter(files, g), "nothing matches %s" % g)

    @staticmethod
    def project_deps():
        block = re.search(r"(?s)^dependencies = \[(.*?)\]", (ROOT / "pyproject.toml").read_text(), re.M).group(1)
        return set(re.findall(r'"([a-z0-9-]+)>=', block))

    def test_dependencies_match_requirements(self):
        req = {l.split(">=")[0].strip() for l in (ROOT / "requirements.txt").read_text().splitlines() if l.strip()}
        self.assertEqual(req, self.project_deps())

    def test_imports_are_declared(self):
        third_party = {"cv2": "opencv-python", "numpy": "numpy", "bleak": "bleak", "pyvirtualcam": "pyvirtualcam"}
        deps = self.project_deps()
        for f in py_files():
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for n in names:
                        top = n.split(".")[0]
                        if top in third_party:
                            self.assertIn(third_party[top], deps)

    def test_entry_points_exist(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        import importlib
        for mod, func in re.findall(r'= "([\w.]+):(\w+)"', text):
            self.assertTrue(callable(getattr(importlib.import_module(mod), func)), mod)

    def test_scripts_reference_existing_modules(self):
        for bat in ROOT.glob("*.bat"):
            for cmd in re.findall(r"-m a6700_webcam (\w+)", bat.read_text()):
                from a6700_webcam import app
                self.assertIn("cmd_" + cmd, dir(app), "%s uses unknown command %s" % (bat.name, cmd))

    def test_version_consistent(self):
        from a6700_webcam import __version__
        self.assertIn('version = "%s"' % __version__, (ROOT / "pyproject.toml").read_text())


if __name__ == "__main__":
    unittest.main()
