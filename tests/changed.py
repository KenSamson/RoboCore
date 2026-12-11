"""Which test suites cover the files that changed? (backlog B4)

    python tests/run_tests.py --changed            since origin/main (incl. uncommitted and new files)
    python tests/run_tests.py --changed --since HEAD~3

What "changed" means: everything that differs from what's on GitHub
(origin/main): uncommitted edits, commits not pushed yet, new files.
Git gives the exact changed lines; file dates aren't used (a pull or a
copy changes them without any real change).

A suite covers a repo module if the module is in the suite's imports,
followed through the repo. For a Python file the picker goes further:
it finds the functions whose lines changed, adds the functions in that
file that call them (and their callers), turns command handlers into
their words (cmd_where -> "where"), and runs only the suites covering
the file that mention one of those names or send one of those commands.
A change outside any function (a constant, module code) runs every
suite covering the file; changed import lines alone don't count.
Files that aren't Python modules are matched by RULES; a suite can add
more with a line near its top:

    COVERS = ["web/templates", "check_live.sh"]

Some files are shared by everything (CORE): a change to one runs every
suite. Files no suite covers (docs, scripts run only on a Pi) are
listed so they can be checked by hand.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

# a change here can break anything: run every suite
CORE = ("robodb.py", "db_init.py", "db/state_", "db/log_", "tests/run_tests.py", "tests/tier.py",
        "tests/changed.py", "requirements.txt")
# new or changed seed settings: suites mentioning the field, plus one quick suite (the seed must load)
SEED = "db/seed_config.sql"
SEED_CHECK = "test_playback"
# non-module files -> the module whose suites cover them
RULES = (("web/templates/", "web/app.py"), ("web/static/", "web/app.py"))
# never tested by the suites (said so, not an error)
NOT_CODE = (".md", ".pdf", ".jpg", ".png", ".gitignore", "LICENSE")


def _git(*a: str) -> list[str]:
    r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.splitlines() if r.returncode == 0 else []


def base_ref(since: str | None = None) -> str:
    if since:
        return since
    return "origin/main" if _git("rev-parse", "--verify", "-q", "origin/main") else "HEAD"


def changed_lines(f: str, base: str) -> set[int] | None:
    """Line numbers (in the file as it is now) that changed since base;
    None = the whole file (new). A deletion counts as the line where it was."""
    if f in _git("ls-files", "--others", "--exclude-standard"):
        return None
    out = set()
    for l in _git("diff", "-U0", base, "--", f):
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", l)
        if m:
            start, n = int(m.group(1)), int(m.group(2) or 1)
            out |= set(range(start, start + n)) if n else {max(1, start)}
    return out


def changed_files(since: str | None = None) -> list[str]:
    """Files changed since `since` (default: origin/main, else HEAD), with
    uncommitted and untracked ones; repo-relative, forward slashes."""
    base = base_ref(since)
    files = set(_git("diff", "--name-only", base)) | set(_git("ls-files", "--others", "--exclude-standard"))
    return sorted(f.strip().replace("\\", "/") for f in files if f.strip() and (ROOT / f.strip()).exists())


def _functions(tree) -> list:
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def changed_names(f: str, lines: set[int] | None) -> set[str] | None:
    """Names to look for in the suites: the changed functions, every function
    in this file that calls them (and so on), and the command words of
    handlers among them. None = a change outside functions (whole file)."""
    if lines is None:
        return None
    try:
        tree = ast.parse((ROOT / f).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    funcs = _functions(tree)
    imports = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            imports |= set(range(n.lineno, (n.end_lineno or n.lineno) + 1))
    text = (ROOT / f).read_text(encoding="utf-8").splitlines()
    top = list(tree.body)
    hit = set()
    for ln in lines:
        inner = [fn for fn in funcs if fn.lineno <= ln <= (fn.end_lineno or fn.lineno)]
        if inner:
            hit.add(min(inner, key=lambda fn: (fn.end_lineno or fn.lineno) - fn.lineno).name)
            continue
        if ln in imports or ln > len(text) or not text[ln - 1].strip() or text[ln - 1].strip().startswith("#"):
            continue
        st = next((n for n in top if n.lineno <= ln <= (n.end_lineno or n.lineno)), None)
        if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            # a constant / module variable: follow whatever uses it
            tg = st.targets if isinstance(st, ast.Assign) else [st.target]
            names_ = {x.id for t in tg for x in ast.walk(t) if isinstance(x, ast.Name)}
            if not names_:
                return None
            hit |= names_
        elif isinstance(st, ast.ClassDef):
            hit.add(st.name)
        elif isinstance(st, ast.Expr) and isinstance(getattr(st, "value", None), ast.Constant):
            continue  # the module's docstring
        else:
            return None  # other module-level code changed
    # callers, within this file, until nothing new
    uses = {fn.name: {x.id for x in ast.walk(fn) if isinstance(x, ast.Name)}
            | {x.attr for x in ast.walk(fn) if isinstance(x, ast.Attribute)} for fn in funcs}
    names, grew = set(hit), True
    while grew:
        new = {caller for caller, used in uses.items() if used & names} - names
        names |= new
        grew = bool(new)
    # handlers in a dict literal ({"where": cmd_where, ...}) and cmd_X names -> command words
    words = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str) and isinstance(v, ast.Name) and v.id in names:
                    words.add(k.value)
    words |= {nm[4:] for nm in names if nm.startswith("cmd_")}
    return names | {"WORD:" + w for w in words}


def mentions(suite_text: str, names: set[str], module: str = "", direct: bool = True) -> list[str]:
    """Which of the names a suite's source mentions. A suite that imports the
    changed module itself: the bare name (not one it defines itself, like its
    own main) or a command word as the start of a quoted message ("where
    Bob"). A suite that only reaches the module through another one: only
    module.name (e.g. L.clock.status)."""
    own = set(re.findall(r"^\s*(?:async\s+)?def\s+(\w+)", suite_text, re.M))
    short = module.rsplit(".", 1)[-1]
    out = []
    for nm in sorted(names):
        if nm.startswith("WORD:"):
            w = nm[5:]
            if direct and re.search(r"""["']""" + re.escape(w) + r"""(?:\b|$)""", suite_text, re.I):
                out.append(f"'{w}' command")
        elif not direct:
            if short and re.search(r"\b" + re.escape(short) + r"\." + re.escape(nm) + r"\b", suite_text):
                out.append(f"{short}.{nm}")
        elif nm not in own and re.search(r"\b" + re.escape(nm) + r"\b", suite_text):
            out.append(nm)
    return out


def _module_file(name: str) -> str | None:
    """'listener' -> 'listener.py'; 'web.app' -> 'web/app.py' (repo files only)."""
    for cand in (name.replace(".", "/") + ".py", name.replace(".", "/") + "/__init__.py"):
        if (ROOT / cand).is_file():
            return cand
    return None


def _imports(path: str) -> set[str]:
    """Repo files a Python file imports (anywhere in it, incl. inside functions)."""
    try:
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()
    out = set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for n in names:
            f = _module_file(n)
            if f:
                out.add(f)
    return out


def covered(suite: Path) -> set[str]:
    """Every repo file a suite exercises: its imports, followed through the
    repo, plus its COVERS line and itself."""
    rel = suite.relative_to(ROOT).as_posix()
    seen, todo = set(), [rel]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        todo.extend(_imports(f) - seen)
    m = re.search(r"^COVERS\s*=\s*\[(.*?)\]", suite.read_text(encoding="utf-8"), re.M | re.S)
    if m:
        seen |= {x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()}
    return seen


def pick(changed: list[str], suites: list[Path], base: str | None = None
         ) -> tuple[dict[str, list[str]], list[str]]:
    """{suite stem: [why, ...]} and what no suite covers (files, or
    file: functions no suite mentions)."""
    base = base_ref(base)
    cover = {s.stem: covered(s) for s in suites}
    texts = {s.stem: s.read_text(encoding="utf-8") for s in suites}
    chosen: dict[str, list[str]] = {}
    uncovered = []
    for f in changed:
        if f == SEED:
            fields = set()
            for ln in changed_lines(f, base) or set():
                m = re.match(r"\s*\('([^']+)',\s*'([^']+)'", ((ROOT / f).read_text(encoding="utf-8").splitlines()
                                                            + [""])[ln - 1])
                if m:
                    fields.add(m.group(2))
            for st, tx in texts.items():
                why = [x for x in sorted(fields) if re.search(r"\b" + re.escape(x) + r"\b", tx)]
                if why:
                    chosen.setdefault(st, []).append(f"{f}: {', '.join(why)}")
            if SEED_CHECK in cover:
                chosen.setdefault(SEED_CHECK, []).append(f"{f} (the seed still loads)")
            continue
        if f.endswith(NOT_CODE) or f.startswith(("docs/", "video/")):
            uncovered.append(f)
            continue
        if any(f == c or (c.endswith(("/", "_")) and f.startswith(c)) for c in CORE):
            for s in cover:
                chosen.setdefault(s, []).append(f"{f} (shared by everything)")
            continue
        target = next((mod for pre, mod in RULES if f.startswith(pre)), f)
        hits = [s for s, files in cover.items()
                if target in files or any(c.endswith("/") and f.startswith(c) for c in files) or f in files]
        if not hits:
            uncovered.append(f)
            continue
        names = changed_names(f, changed_lines(f, base)) if f.endswith(".py") and target == f else None
        if names is None:
            # not Python, a new file, or module code changed: the suites that import it
            # directly (or name it in COVERS), not those that only reach it through another module
            mod = Path(target).with_suffix("").as_posix().replace("/", ".")
            direct = [s for s in hits if target in _imports(f"tests/{s}.py") or s == Path(f).stem
                      or re.search(r"^COVERS\s*=.*" + re.escape(target.split("/")[0]), texts[s], re.M)
                      or re.search(r"\b" + re.escape(mod) + r"\.", texts[s])]
            for s in direct or hits:
                chosen.setdefault(s, []).append(f + ("" if direct else " (reached only through other modules)"))
            continue
        if not names:
            continue  # only imports, blank lines or comments
        found = False
        for s in hits:
            mod = Path(f).with_suffix("").as_posix().replace("/", ".")
            why = (["its own suite"] if s == Path(f).stem else
                   mentions(texts[s], names, mod, direct=f in _imports(f"tests/{s}.py")))
            if why:
                found = True
                chosen.setdefault(s, []).append(f"{f}: {', '.join(why[:4])}" + (" ..." if len(why) > 4 else ""))
        if not found:
            plain = sorted(n for n in names if not n.startswith("WORD:"))
            uncovered.append(f"{f}: {', '.join(plain[:4])} (no suite mentions them)")
    return chosen, uncovered
