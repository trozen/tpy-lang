"""tpy-inspect with the compiler: what `tpyc --inspect` records is what is served."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tpy_inspect import server

_LIBRARY = ["--no-stdlib", "-L", str(Path(__file__).parents[3] / "tests" / "new_thir" / "lib")]
_WORKS = "from tpy import int32\ndef f(n: int32) -> int32:\n    return n\nx = f(1)\n"
_REFUSED = "class A[T]:\n    pass\n\nclass B[T]:\n    pass\n"


def test_tpy_inspect_serves_what_the_compile_recorded(tmp_path, monkeypatch, capfd) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prog.py").write_text(_REFUSED)
    # Next to the program, a module called like one of Python's.
    (tmp_path / "json.py").write_text("raise ImportError\n")
    # A worker of xdist on another host has an empty entry there, which is this directory.
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))))
    served = []
    monkeypatch.setattr(server.InspectServer, "serve_forever",
                        lambda self: served.append(json.loads(self.program)))
    assert server.main(["prog.py", "--no-open", "--port", "0", *_LIBRARY]) == 0
    assert [e["line"] for e in served[0]["errors"]] == [1, 4]
    out, err = capfd.readouterr()
    assert out == "" and "prog.py:1: error:" in err and "http://localhost:" in err


@pytest.mark.parametrize("source, options, status", [
    ("x: int = 'no'\n", [], 1), (_WORKS, ["--build"], 2)], ids=["error", "usage"])
def test_tpy_inspect_ends_as_a_compile_without_a_recording(source, options, status, tmp_path,
                                                          monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prog.py").write_text(source)
    monkeypatch.setattr(server, "InspectServer", None)
    assert server.main(["--no-open", "prog.py", *options, *_LIBRARY]) == status
