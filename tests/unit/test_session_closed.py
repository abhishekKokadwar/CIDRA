"""A sandbox session used outside its `with` block fails with a plain message,
not an AttributeError on None. No Docker needed: nothing is started."""

import io
import tarfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from cidra.sandbox.runner import Session


@pytest.mark.req("M1-JUNIT")
def test_read_file_distinguishes_empty_from_over_limit():
    session = Session(Path("."))
    session.container = Mock()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        tar.addfile(tarfile.TarInfo("empty"))
    session.container.get_archive.return_value = ([archive.getvalue()], {"size": 0})
    assert session.read_file("/empty", max_bytes=0) == b""

    # Reject by size before consuming the archive.
    session.container.get_archive.return_value = (None, {"size": 1})
    assert session.read_file("/large", max_bytes=0) is None


def test_a_session_that_is_not_open_says_so():
    session = Session(Path("."))
    with pytest.raises(RuntimeError, match="sandbox session is not open"):
        session.run("test", "pytest")
    with pytest.raises(RuntimeError, match="sandbox session is not open"):
        session.read_file("x.py")
