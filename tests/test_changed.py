"""tests/changed.py: which suites cover what changed (backlog B4).

Run: python tests/test_changed.py   (or python tests/run_tests.py for all)
Builds a tiny throwaway git repo with two modules and three suites;
never touches this repo's git state.
"""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import changed as ch

res = []
def ok(c, m, g=""): print(("PASS " if c else "FAIL ") + m + (f"\n     {g!r}" if g != "" else "")); res.append(bool(c))

root = Path(tempfile.mkdtemp(prefix="robocore-changed-"))
def w(rel, text):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text, encoding="utf-8")
def git(*a): subprocess.run(["git", *a], cwd=root, capture_output=True, check=True)

w("util.py", "LIMIT = 5\n\ndef helper(x):\n    return x + 1\n")
w("bot.py", '''"""The bot."""
import util

GREETING = "hi"


def fmt(x):
    return util.helper(x)


def cmd_where(msg):
    return fmt(1)


def cmd_ping(msg):
    return GREETING


def loop():
    return None


COMMANDS = {"where": cmd_where, "ping": cmd_ping}
''')
w("db/seed_config.sql", "('bot', 'alert_min', '10', 'x', 'seed'),\n('bot', 'other', '1', 'y', 'seed'),\n")
w("tests/test_a.py", 'import bot\nasync def main():\n    await dm("Owner", "where Bob")\n')
w("tests/test_b.py", 'import bot\ndef main():\n    bot.cmd_ping({})  # alert_min\n')
w("tests/test_c.py", 'import util\nprint(util.LIMIT)\n')
w("tests/test_playback.py", "import bot\n")
w("check_live.sh", "echo hi\n")
git("init", "-q"); git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
ch.ROOT = root
SUITES = sorted((root / "tests").glob("test_*.py"))

def picked(edit_rel=None, old=None, new=None):
    if edit_rel:
        p = root / edit_rel; p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    files = ch.changed_files("HEAD")
    chosen, unc = ch.pick(files, SUITES, "HEAD")
    git("checkout", "-q", "--", "."); git("clean", "-qfd")
    return chosen, unc

c, u = picked("bot.py", "return fmt(1)", "return fmt(2)")
ok(set(c) == {"test_a"} and "'where' command" in c["test_a"][0], "a command handler changed: the suite that sends that command", c)
c, u = picked("bot.py", "return util.helper(x)", "return util.helper(x) * 2")
ok(set(c) == {"test_a"} and "'where' command" in c["test_a"][0], "a helper changed: suites reaching it through its callers ('where')", c)
c, u = picked("bot.py", 'GREETING = "hi"', 'GREETING = "hello"')
ok(set(c) == {"test_b"} and "cmd_ping" in c["test_b"][0], "a constant changed: whoever uses it (cmd_ping)", c)
c, u = picked("bot.py", "def loop():\n    return None", "def loop():\n    return 1")
ok(c == {} and any("loop" in x and "no suite mentions" in x for x in u), "a function no suite mentions: listed to check by hand, nothing run", u)
c, u = picked("bot.py", "import util\n", "import util\nimport os\n")
ok(c == {} and u == [], "an import line alone: nothing", (c, u))
c, u = picked("bot.py", "def loop():", "print('x')\n\n\ndef loop():")
ok(set(c) == {"test_a", "test_b", "test_playback"}, "module code changed: the suites importing it directly", c)
c, u = picked("util.py", "LIMIT = 5", "LIMIT = 6")
ok("test_c" in c and "test_a" not in c and "test_b" not in c, "util.LIMIT: only the suite that uses util.LIMIT (not those reaching util through bot)", c)
w("newmod.py", "X = 1\n"); w("tests/test_c.py", "import util, newmod\nprint(util.LIMIT)\n")
files = ch.changed_files("HEAD"); c, u = ch.pick(files, sorted((root / "tests").glob("test_*.py")), "HEAD")
git("checkout", "-q", "--", "."); git("clean", "-qfd")
ok("test_c" in c and any("newmod.py" in x for x in c["test_c"]), "a new file (untracked): the suites importing it", c)
c, u = picked("db/seed_config.sql", "'alert_min', '10'", "'alert_min', '20'")
ok(set(c) == {"test_b", "test_playback"} and "alert_min" in c["test_b"][0], "a seed setting: suites naming it + the seed still loads", c)
c, u = picked("check_live.sh", "hi", "hello")
ok(c == {} and u == ["check_live.sh"], "check_live.sh: no suite covers it, listed", u)
w("db/state_v99.sql", "-- new\n")
files = ch.changed_files("HEAD"); c, u = ch.pick(files, SUITES, "HEAD")
git("clean", "-qfd")
ok(set(c) == {p.stem for p in SUITES}, "a schema file: every suite", sorted(c))
w("README.md", "x\n"); files = ch.changed_files("HEAD"); c, u = ch.pick(files, SUITES, "HEAD"); git("clean", "-qfd")
ok(c == {} and u == ["README.md"], "docs: nothing to run")

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
