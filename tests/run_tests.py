"""Run the whole test suite:  python tests/run_tests.py [--coverage] [pattern]

--coverage reports line coverage per module using only the standard library (no extra packages).
"""
import dis
import os
import sys
import threading
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent / "a6700_webcam"
sys.path[:0] = [str(HERE), str(HERE.parent)]


def executable_lines(path):
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    lines, todo = set(), [code]
    while todo:
        c = todo.pop()
        lines |= {ln for _, ln in dis.findlinestarts(c) if ln}
        todo += [k for k in c.co_consts if isinstance(k, types.CodeType)]
    return lines


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cover = "--coverage" in sys.argv
    hits = {}
    pkg = str(PKG)

    def tracer(frame, event, arg):
        f = frame.f_code.co_filename
        if not f.startswith(pkg):
            return None

        def local(frame, event, arg):
            if event == "line":
                hits.setdefault(frame.f_code.co_filename, set()).add(frame.f_lineno)
            return local
        hits.setdefault(f, set()).add(frame.f_lineno)
        return local

    if cover:
        sys.settrace(tracer)
        threading.settrace(tracer)
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern=(args[0] if args else "test_*.py"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if cover:
        sys.settrace(None)
        threading.settrace(None)
        print("\nCoverage (lines executed / executable):")
        total_hit = total = 0
        for f in sorted(PKG.glob("*.py")):
            ex = executable_lines(f)
            hit = len(ex & hits.get(str(f), set()))
            total_hit, total = total_hit + hit, total + len(ex)
            print("  %-14s %4d / %4d  %3.0f%%" % (f.name, hit, len(ex), 100 * hit / max(1, len(ex))))
        print("  %-14s %4d / %4d  %3.0f%%" % ("TOTAL", total_hit, total, 100 * total_hit / max(1, total)))
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
