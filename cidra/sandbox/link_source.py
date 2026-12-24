"""Point the project's installed copy back at the checkout, as `pip install -e` would.

With no install command, a pyproject.toml project is installed with its own
dependencies (`pip install '.[test]' --target SITE`). That puts a copy of the
project, as it was at the failing commit, on the sandbox's PYTHONPATH. The tests
would import that copy, so a patch to the checkout would never run and every fix
would read as "still failing". After the install, each top-level package or module
of the project (pip records the project's source as file:///work) is replaced by a
link to the same name in the checkout, under src/ or at its root: reproduction
then runs the base code and verification the patched code. Dependencies stay
installed copies.

A build can also write files inside the package (hatch-vcs and setuptools-scm write
_version.py). The checkout does not have them, so they are set aside under GENERATED,
at their place in the checkout; Session.install adds them to the test container's copy.

Runs inside the install container (Session.install passes this file's source to
`python -c`), so it uses the standard library only.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys

COMPILED = (".so", ".pyd")
GENERATED = ".cidra-generated"


def link(site: str, work: str, checkout: set[str] | None = None) -> list[str]:
    """Replace the project's installed top-level names in `site` with links into `work`.
    Returns the names linked."""
    site_dir, work_dir = pathlib.Path(site), pathlib.Path(work)
    linked = []
    for info in sorted(site_dir.glob("*.dist-info")):
        try:
            url = json.loads((info / "direct_url.json").read_text())["url"]
            record = (info / "RECORD").read_text()
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not installed from a local directory (PEP 610), or no RECORD
        if url.rstrip("/") != work_dir.as_uri():
            continue  # a dependency, not the project itself
        tops = {line.split(",", 1)[0].split("/", 1)[0] for line in record.splitlines() if line.strip()}
        for top in sorted(tops):
            installed = site_dir / top
            # A build can write a module beside the source (e.g. _black_version.py).
            # Only the installer has that file. Linking it would break the test container.
            source = next((work_dir / name for name in (f"src/{top}", top)
                           if (checkout is None or name in checkout) and (work_dir / name).exists()), None)
            if (source is None or not installed.exists() or installed.is_symlink()
                    or source.is_dir() != installed.is_dir()):
                continue  # metadata, scripts, or a name that is not in the checkout
            if installed.is_dir() and any(f.suffix in COMPILED for f in installed.rglob("*")):
                # ponytail: a package with built extensions keeps its installed copy (the
                # checkout has no built .so); such a project sets install_command instead.
                continue
            if installed.is_dir():
                root = source.relative_to(work_dir)
                for f in installed.rglob("*"):
                    path = root / f.relative_to(installed)
                    known = (work_dir / path).exists() if checkout is None else path.as_posix() in checkout
                    if f.is_file() and not known and "__pycache__" not in path.parts:
                        kept = site_dir / GENERATED / path
                        kept.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(f, kept)
                shutil.rmtree(installed)
            else:
                installed.unlink()
            installed.symlink_to(source, target_is_directory=source.is_dir())
            linked.append(top)
    return linked


if __name__ == "__main__":
    names = pathlib.Path(sys.argv[3]).read_bytes().split(b"\0")
    print(" ".join(link(sys.argv[1], sys.argv[2], {os.fsdecode(name) for name in names if name})))
