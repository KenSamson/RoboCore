#!/usr/bin/env python3
"""Run every RoboCore test suite (tests/test_*.py) and summarise.

    python tests/run_tests.py            all suites
    python tests/run_tests.py rooms      only suites whose name contains 'rooms'
    python tests/run_tests.py -v         show every PASS line too

Each suite runs in its own process with a fresh, throwaway ROBOCORE_DATA
folder and a fake radio: no hardware, no real databases, no airtime.
Exit code 0 only if every suite passed. Works on the PC and on the Pi
(stop nothing: the radio is never opened).
"""
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "-v" in sys.argv
    suites = sorted(p for p in HERE.glob("test_*.py") if not args or any(a in p.stem for a in args))
    total_ok = total = 0
    failed = []
    for p in suites:
        with tempfile.TemporaryDirectory(prefix="robocore-test-") as tmp:
            env = dict(os.environ, ROBOCORE_DATA=os.path.join(tmp, "data"), PYTHONIOENCODING="utf-8")
            t0 = time.time()
            try:
                r = subprocess.run([sys.executable, str(p)], cwd=tmp, env=env, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=600)
                out = r.stdout + r.stderr
                code = r.returncode
            except subprocess.TimeoutExpired:
                out, code = "TIMEOUT after 600 s", 1
        m = re.findall(r"^(\d+)/(\d+) passed$", out, re.M)
        ok, n = (int(m[-1][0]), int(m[-1][1])) if m else (0, 0)
        good = code == 0 and m and ok == n
        total_ok += ok
        total += n
        print(f"{'ok  ' if good else 'FAIL'} {p.stem:16} {ok}/{n}  ({time.time() - t0:.0f}s)")
        for line in out.splitlines():
            if line.startswith("FAIL") or (verbose and line.startswith("PASS")):
                print("     " + line)
        if not good:
            failed.append(p.stem)
            if not m or code != 0:  # crashed: show the end of the output
                print("\n".join("     " + l for l in out.splitlines()[-15:]))
    print(f"\n{total_ok}/{total} cases passed in {len(suites)} suites"
          + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed or not suites else 0


if __name__ == "__main__":
    sys.exit(main())
