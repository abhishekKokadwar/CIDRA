"""link_source: after the install step, the project's own installed copy points back
at the checkout, so the tests import the code a patch changes (ROADMAP M4).
tests/integration/test_patched_source_sandbox.py runs it in the real sandbox."""

import json
import os
import pathlib
import runpy

import pytest

from cidra.sandbox import link_source

pytestmark = [pytest.mark.req("M4-INSTALL"),
              pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows; "
                                                         "the Linux unit job and the sandbox run these")]


def test_installer_loads_without_subscriptable_builtin_lists(tmp_path):
    # Python 3.7 and 3.8 can execute the script but cannot evaluate list[str].
    script = runpy.run_path(link_source.__file__, init_globals={"list": object})
    assert script["link"](str(tmp_path), str(tmp_path)) == []


def _dist(site: pathlib.Path, name: str, url: str | None, files: dict[str, str]):
    """A pip --target install of `name`: its files, a RECORD and, from a directory, direct_url.json."""
    info = site / f"{name}-0.1.0.dist-info"
    info.mkdir(parents=True)
    for path, text in files.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    (info / "RECORD").write_text("".join(f"{p},sha256=x,1\n" for p in [*files, f"{info.name}/RECORD"]))
    if url:
        (info / "direct_url.json").write_text(json.dumps({"url": url, "dir_info": {}}))


@pytest.fixture
def dirs(tmp_path):
    site, work = tmp_path / "site", tmp_path / "work"
    site.mkdir()
    work.mkdir()
    return site, work


def test_generated_version_module_keeps_its_installed_copy(dirs):
    site, work = dirs
    (work / "calc.py").write_text("from _version import version")
    (work / "_version.py").write_text("version = 'build'")
    _dist(site, "calc", work.as_uri(), {"calc.py": "", "_version.py": "version = 'installed'"})
    assert link_source.link(str(site), str(work), checkout={"calc.py"}) == ["calc.py"]
    assert not (site / "_version.py").is_symlink()
    assert (site / "_version.py").read_text() == "version = 'installed'"


def test_the_projects_package_and_module_point_at_the_checkout(dirs):
    site, work = dirs
    (work / "calcpkg").mkdir()
    (work / "calcpkg" / "__init__.py").write_text("PATCHED = True\n")
    (work / "helpers.py").write_text("PATCHED = True\n")
    _dist(site, "calcpkg", work.as_uri(), {"calcpkg/__init__.py": "PATCHED = False\n",
                                           "helpers.py": "PATCHED = False\n", "bin/calc": "#!"})
    assert link_source.link(str(site), str(work)) == ["calcpkg", "helpers.py"]
    assert (site / "calcpkg").resolve() == (work / "calcpkg").resolve()
    assert (site / "calcpkg" / "__init__.py").read_text() == "PATCHED = True\n"  # a patch to /work shows
    assert (site / "helpers.py").read_text() == "PATCHED = True\n"
    assert (site / "bin" / "calc").read_text() == "#!" and not (site / "bin").is_symlink()  # not in the checkout


def test_a_src_layout_points_at_src(dirs):
    site, work = dirs
    (work / "src" / "calcpkg").mkdir(parents=True)
    (work / "src" / "calcpkg" / "__init__.py").write_text("PATCHED = True\n")
    _dist(site, "calcpkg", work.as_uri() + "/", {"calcpkg/__init__.py": "PATCHED = False\n"})
    assert link_source.link(str(site), str(work)) == ["calcpkg"]
    assert (site / "calcpkg").resolve() == (work / "src" / "calcpkg").resolve()


def test_dependencies_stay_installed_copies(dirs):
    site, work = dirs
    (work / "six.py").write_text("# the repo happens to have a file named like a dependency\n")
    _dist(site, "six", None, {"six.py": "PY3 = True\n"})                                      # from PyPI
    _dist(site, "other", (work.parent / "elsewhere").as_uri(), {"six.py": "PY3 = True\n"})  # another directory
    assert link_source.link(str(site), str(work)) == []
    assert not (site / "six.py").is_symlink() and (site / "six.py").read_text() == "PY3 = True\n"


def test_a_package_with_built_extensions_keeps_its_installed_copy(dirs):
    site, work = dirs
    (work / "fastpkg").mkdir()
    (work / "fastpkg" / "__init__.py").write_text("")
    _dist(site, "fastpkg", work.as_uri(), {"fastpkg/__init__.py": "", "fastpkg/_speed.cpython-311.so": ""})
    assert link_source.link(str(site), str(work)) == []
    assert not (site / "fastpkg").is_symlink()


def test_an_install_of_nothing_links_nothing(dirs):
    site, work = dirs
    assert link_source.link(str(site / "missing"), str(work)) == []


@pytest.mark.req("SETUP-AUTO")
def test_a_file_the_build_wrote_inside_the_package_is_set_aside_for_the_checkout(dirs):
    site, work = dirs
    (work / "src" / "calcpkg").mkdir(parents=True)
    (work / "src" / "calcpkg" / "__init__.py").write_text("PATCHED = True\n")
    (work / "src" / "calcpkg" / "_version.py").write_text("built in place")  # not in the checkout's listing
    _dist(site, "calcpkg", work.as_uri(), {"calcpkg/__init__.py": "PATCHED = False\n", "calcpkg/_version.py": "v = 1\n",
                                           "calcpkg/__pycache__/x.pyc": "", "calcpkg/data/t.mo": "m"})
    checkout = {"src", "src/calcpkg", "src/calcpkg/__init__.py"}
    assert link_source.link(str(site), str(work), checkout) == ["calcpkg"]
    aside = site / link_source.GENERATED
    kept = {p.relative_to(aside).as_posix(): p.read_text() for p in aside.rglob("*") if p.is_file()}
    assert kept == {"src/calcpkg/_version.py": "v = 1\n", "src/calcpkg/data/t.mo": "m"}  # never the package's own files
