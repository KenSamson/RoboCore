#!/usr/bin/env python3
"""Run the RoboCore test suites (tests/test_*.py) and summarise.

    python tests/run_tests.py            regression tier (before a small deploy)
    python tests/run_tests.py --full     everything (schema/federation changes,
                                         releases, or when the owner asks)
    python tests/run_tests.py rooms      only suites whose name contains 'rooms'
    python tests/run_tests.py -v         show every PASS (and SKIP) line too
    python tests/run_tests.py --changed  only the suites covering what changed since
                                         origin/main (git; see tests/changed.py);
                                         --since REF to compare with another commit

Tiers: tests/tier.py. A suite with the line  TIER = "full"  runs only with
--full; a suite's full-only sections print "SKIP (full only) ..." lines.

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
    argv = sys.argv[1:]
    since = None
    if "--since" in argv:
        i = argv.index("--since")
        since = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
    args = [a for a in argv if not a.startswith("-")]
    verbose = "-v" in argv
    full = "--full" in argv
    tier = "full" if full else "regression"
    suites = sorted(p for p in HERE.glob("test_*.py") if not args or any(a in p.stem for a in args))
    if "--changed" in argv or since:
        import changed as ch
        files = ch.changed_files(since)
        chosen, uncovered = ch.pick(files, suites, since)
        print(f"Changed since {ch.base_ref(since)}: {len(files)} file(s)")
        for s in sorted(chosen):
            why = "; ".join(chosen[s])
            print(f"  {s:16} <- {why[:150]}{'...' if len(why) > 150 else ''}")
        skipped_s = [p.stem for p in suites if p.stem not in chosen]
        if skipped_s:
            print("  not needed: " + ", ".join(skipped_s))
        code_left = [u for u in uncovered if not u.endswith(ch.NOT_CODE) and not u.startswith(("docs/", "video/"))]
        if code_left:
            print("  no suite covers (check by hand): " + "; ".join(code_left))
        print()
        suites = [p for p in suites if p.stem in chosen]
        if not suites:
            print("Nothing to run: no code a suite covers has changed.")
            return 0
    total_ok = total = skipped = 0
    failed, whole = [], []
    t_all = time.time()
    for p in suites:
        if not full and re.search(r'^TIER = "full"', p.read_text(encoding="utf-8"), re.M):
            whole.append(p.stem)
            print(f"skip {p.stem:16} (full only)")
            continue
        with tempfile.TemporaryDirectory(prefix="robocore-test-") as tmp:
            env = dict(os.environ, ROBOCORE_DATA=os.path.join(tmp, "data"), PYTHONIOENCODING="utf-8",
                       ROBOCORE_TESTS=tier)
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
        skips = len(re.findall(r"^SKIP \(full only\)", out, re.M))
        skipped += skips
        print(f"{'ok  ' if good else 'FAIL'} {p.stem:16} {ok}/{n}  ({time.time() - t0:.0f}s)"
              + (f"  {skips} section(s) full only" if skips else ""))
        for line in out.splitlines():
            if line.startswith("FAIL") or (verbose and line.startswith(("PASS", "SKIP"))):
                print("     " + line)
        if not good:
            failed.append(p.stem)
            if not m or code != 0:  # crashed: show the end of the output
                print("\n".join("     " + l for l in out.splitlines()[-15:]))
    ran = len(suites) - len(whole)
    print(f"\n{total_ok}/{total} cases passed in {ran} suites ({tier}, {time.time() - t_all:.0f}s)"
          + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    if not full and (skipped or whole):
        print(f"Not run (full only): {skipped} section(s)" + (f", suites {', '.join(whole)}" if whole else "")
              + ". python tests/run_tests.py --full runs everything.")
    return 1 if failed or not ran else 0


if __name__ == "__main__":
    sys.exit(main())
