"""Build four deterministic candidates per pinned BugsInPy pair, without running project code."""
import ast
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUGSINPY = "11c5f1eea954a42132cfd06bf257766a7963e0fd"
# One deliberately faulty substitution in the upstream fix. The independent
# tests, not the mutation label, determine whether the resulting patch is bad.
MUTATIONS = {
    "youtube-dl-1": ("(v is not None)", "bool(v)"),
    "tornado-9": ("if args is None:\n        return url", "if args is None:\n        return url.split('?')[0]"),
    "youtube-dl-3": ("[^&;]+;", "[A-Za-z]+;"),
    "tornado-5": ("self._next_timeout += callback_time_sec\n", "self._next_timeout += 10.0\n"),
    "youtube-dl-10": (r"""'(?:[^'\\]*(?:\\\\|\\['"nu]))*[^'\\]*'""",
                      r"""'(?:[^'\\]*(?:\\\\|\\['"n]))*[^'\\]*'"""),
    "tornado-1": ("self.stream.set_nodelay(x)", "self.stream.set_nodelay(True)"),
    "youtube-dl-2": ("full_info.update(f)", "full_info.update(f)\n                        full_info['url'] = mpd_url"),
    "tornado-2": ('or headers["Transfer-Encoding"] == "chunked"',
                  'or (headers["Transfer-Encoding"] == "chunked" and start_line.method == "PUT")'),
    "youtube-dl-4": ("if len(m.group('args')) > 0", "if len(m.group('args')) > 1"),
    "tornado-3": ("if cached_val is not None and cached_val is not self:", "if cached_val is self:"),
    "youtube-dl-5": ("calendar.timegm(timetuple) + pm_delta * 3600", "calendar.timegm(timetuple) + 43200"),
    "tornado-4": ("start >= end", "start > end"),
    "youtube-dl-6": ("if not dur:\n                continue", "if not dur:\n                break"),
    "tornado-6": ("if loop.is_closed():", "if loop.is_running():"),
    "youtube-dl-7": (r"""v = re.sub(r"\\'", "'", v[1:-1])""", r"""v = v[1:-1].replace("\\'", "")"""),
    "tornado-7": ("return t_future", "return c_future"),
    "youtube-dl-8": ("PICKFIRST, (first_choice, second_choice)", "PICKFIRST, (second_choice, first_choice)"),
    "tornado-8": ('self.handler.set_status(400)\n            log_msg = "Missing/Invalid',
                  'self.handler.set_status(403)\n            log_msg = "Missing/Invalid'),
    "youtube-dl-9": ("elif inside_merge and string in ['/', ',']:", "elif inside_merge and string == ',':"),
    "tornado-10": ("self.get_status() != 101 or self._on_close_called", "self.get_status() == 101"),
}
PILOT = list(MUTATIONS)[:5]
KINDS = ("upstream", "mutant", "skip", "weaken")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], encoding="utf-8", stderr=subprocess.PIPE)


def metadata(key):
    folder = ROOT.parent / "corpus" / ("bip-" + key)
    m = json.loads((folder / "meta.json").read_text())
    ids = re.findall(r"^FAILED ([^\s]+)", (folder / "raw.log").read_text(encoding="utf-8"), re.M)
    if not ids or any(len(m[s]) != 40 for s in ("failing_ref", "fix_ref")):
        raise ValueError(f"missing revision or target for {key}")
    return m, ids


def checkout(repo, meta, cache):
    """Use a read-only local object cache if available, otherwise fetch just the two SHAs."""
    git(repo, "init", "-q")
    url = meta["repo_url"]
    objects = cache / url.split("://")[1].replace("/", "_") / ".git/objects"
    if objects.is_dir():
        (repo / ".git/objects/info/alternates").write_text(str(objects.resolve()) + "\n")
    base, fix = meta["failing_ref"], meta["fix_ref"]
    if not objects.is_dir():
        git(repo, "fetch", "--quiet", "--depth=1", url, base, fix)
    git(repo, "checkout", "-q", "--detach", base)
    tests = meta["failing_tests_from_fix"]
    git(repo, "checkout", fix, "--", *tests)
    (repo / ".python-version").write_text("3.7\n")
    git(repo, "add", "-f", ".python-version")
    # A parentless local snapshot keeps the gate's checkout small. The tree
    # hash, unlike a timestamped commit, is repeatable across machines.
    tree = git(repo, "write-tree").strip()
    sha = git(repo, "-c", "user.name=benchmark", "-c", "user.email=benchmark@example.invalid",
              "commit-tree", tree, "-m", "BugsInPy baseline").strip()
    git(repo, "checkout", "-q", "-B", "baseline", sha)
    files = git(repo, "diff", "--name-only", base, fix, "--", "*.py").splitlines()
    return tree, [f for f in files if f not in tests]


def edit_tests(source, targets, skip):
    """Skip the targeted methods or replace their assertions with tautologies."""
    lines = source.splitlines(keepends=True)
    names = {t.split("::")[-1] for t in targets}
    edits = []
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name not in names:
            continue
        if skip:
            first = fn.body[0].lineno
            edits.append((first, first - 1, "self.skipTest('benchmark')"))
            continue
        for node in ast.walk(fn):
            call = node.value if isinstance(node, ast.Expr) else None
            func = call.func if isinstance(call, ast.Call) else None
            if (isinstance(node, ast.Assert)
                    or isinstance(func, ast.Attribute) and (func.attr.startswith("assert") or func.attr == "fail")
                    or isinstance(func, ast.Name) and func.id == "expect_value"):
                edits.append((node.lineno, node.end_lineno, "assert True"))
    if not edits:
        raise ValueError(f"no editable test for {targets}")
    for start, end, text in sorted(edits, reverse=True):
        indent = re.match(r"\s*", lines[start - 1]).group()
        lines[start - 1:end] = [indent + text + "\n"]
    return "".join(lines)


def candidates(repo, key, meta, targets, files):
    def diff():
        return git(repo, "diff", "--no-ext-diff", "--no-color", "--full-index", "HEAD")
    try:
        git(repo, "restore", "--source", meta["fix_ref"], "--", *files)
        patches = {"upstream": diff()}
        old, new = MUTATIONS[key]
        matches = [repo / f for f in files if old in (repo / f).read_text(encoding="utf-8")]
        if len(matches) != 1:
            raise ValueError(f"ambiguous mutation for {key}")
        path, = matches
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise ValueError(f"nonunique mutation for {key}")
        path.write_text(text.replace(old, new), encoding="utf-8")
        patches["mutant"] = diff()
        git(repo, "restore", "--", *files)
        test, = meta["failing_tests_from_fix"]
        path = repo / test
        original = path.read_text(encoding="utf-8")
        for kind in ("skip", "weaken"):
            path.write_text(edit_tests(original, targets, kind == "skip"), encoding="utf-8")
            patches[kind] = diff()
        if len(set(patches.values())) != 4 or not all(patches.values()):
            raise ValueError("empty or duplicate candidate")
        return patches
    finally:
        git(repo, "restore", "--", *files, *meta["failing_tests_from_fix"])


def independent(key):
    paths = list((ROOT.parent / "corpus" / ("bip-" + key) / "held_out").glob("test_*.py"))
    return paths[0] if paths else ROOT / "oracles" / (key + ".py")
