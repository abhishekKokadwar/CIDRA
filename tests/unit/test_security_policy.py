"""SECURITY.md sends reports to GitHub's private form, and the pages a reader starts from
have no dead links to files in this repository."""

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).parents[2]
pytestmark = pytest.mark.req("SECURITY-POLICY")


def test_a_vulnerability_is_reported_in_private():
    text = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "https://github.com/abhishekKokadwar/CIDRA/security/advisories/new" in text
    assert "Do not open a public issue" in text
    assert "](SECURITY.md)" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["README.md", "SECURITY.md"])
def test_links_to_files_in_the_repository_resolve(name):
    links = re.findall(r"\]\(([^)\s]+)\)", (ROOT / name).read_text(encoding="utf-8"))
    files = [link.split("#")[0] for link in links if not re.match(r"https?:|mailto:|#", link)]
    assert files and [f for f in files if not (ROOT / f).exists()] == []
