"""Where no backend is connected, every way into one -- `tpyc`, `tpy`, the
REPL, an extension build, the IR dumps -- stops with one ordinary error at a
source line, and leaves nothing behind."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from . import backend, cli, get_lib_dir
from .repl import REPLSession
from .toolchain import CppCompilerConfig

_PROG = """\
import math

LIMIT = 2


def twice(n: int) -> int:
    return 2 * n


print(twice(LIMIT))
"""

_EXT = """\
__tpy__ = {"mod": "ext"}
from tpy import int32
from tpy.extern import export


@export
def twice(n: int32) -> int32:
    return 2 * n
"""

_NOT_SUPPORTED = "error: compiling to C++ is not supported yet"


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    """`run("tpyc", *argv)` in a fresh directory: the exit status and the
    output. The C++ compiler does not exist, so nothing can be built."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_resolve_cpp_config",
                        lambda args: CppCompilerConfig(compiler=[str(tmp_path / "no-cxx")]))

    def call(program: str, *argv: str) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", [program, *argv])
        rc = cli.main_tpyc() if program == "tpyc" else cli.main_tpy()
        captured = capsys.readouterr()
        return rc, captured.out, captured.err
    return call


def _files(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in tmp_path.rglob("*") if p.is_file())


@pytest.mark.parametrize("argv", [
    ("tpyc", "prog.py"),
    ("tpyc", "prog.py", "-o", "out"),
    ("tpyc", "prog.py", "--dump-code"),
    ("tpyc", "prog.py", "--build"),
    ("tpy", "prog.py"),
], ids=["emit", "emit_to", "dump_code", "build", "run"])
def test_a_program_stops_at_its_first_statement(argv, run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_PROG)
    rc, out, err = run(*argv)
    assert rc == 1
    assert out == ""
    assert [line for line in err.splitlines() if "error" in line] == [
        f"prog.py:3: {_NOT_SUPPORTED}"]
    assert "Traceback" not in err
    # No C++, no binary, and no build-cache manifest a rerun could hit.
    assert _files(tmp_path) == ["prog.py"]


@pytest.mark.parametrize("argv", [("--build",), ("-o", "out")], ids=["build", "emit"])
def test_an_extension_stops_at_its_first_definition(argv, run, tmp_path) -> None:
    (tmp_path / "ext.py").write_text(_EXT)
    rc, out, err = run("tpyc", "ext.py", *argv)
    assert (rc, out) == (1, "")
    [error] = [line for line in err.splitlines() if "error" in line]
    assert error in (f"ext.py:6: {_NOT_SUPPORTED}", f"ext.py:7: {_NOT_SUPPORTED}")
    assert "Traceback" not in err
    assert _files(tmp_path) == ["ext.py"]


def test_a_program_without_a_statement_names_its_file(run, tmp_path) -> None:
    (tmp_path / "empty.py").write_text("")
    rc, _out, err = run("tpyc", "empty.py")
    assert rc == 1
    assert f"empty.py: {_NOT_SUPPORTED}" in err.splitlines()


@pytest.mark.parametrize("source, line", [
    ('"""Doc."""\n\nimport math\nimport os\n', 3),
    ("import math\n\ntype A = int | str\n", 3),
    ("\nimport math\n1\n", 2),
], ids=["imports", "alias", "bare_constant"])
def test_a_program_without_a_definition_stops_at_an_earlier_line(
        source, line, run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(source)
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1
    assert [x for x in err.splitlines() if "error" in x] == [f"prog.py:{line}: {_NOT_SUPPORTED}"]


def test_a_program_without_an_entry_module_is_an_internal_error() -> None:
    with pytest.raises(RuntimeError, match="without an entry module: no modules"):
        backend.emit([], backend.CodeGenOptions(), glue=False)


def test_the_frontends_own_error_comes_first(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text("x: int = 'no'\n")
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1
    assert "prog.py:1: error:" in err and _NOT_SUPPORTED not in err


@pytest.mark.parametrize("ir", ["thir", "mir"])
def test_a_dump_says_which_ir_is_missing(ir, run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_PROG)
    rc, out, err = run("tpyc", "prog.py", f"--dump-{ir}")
    assert (rc, out) == (1, "")
    assert f"prog.py:3: error: --dump-{ir} is not supported yet" in err.splitlines()


@pytest.mark.parametrize("other", ["--build", "--exec", "--dump-code", "--dump-thir"])
def test_a_dump_is_the_only_action(other, run, capsys) -> None:
    with pytest.raises(SystemExit) as error:
        run("tpyc", "--dump-mir", other, "-c", "pass")
    assert error.value.code == 2
    assert "--dump-mir cannot be combined" in capsys.readouterr().err


def test_the_repl_reports_the_input_and_goes_on() -> None:
    session = REPLSession(lib_dirs=[get_lib_dir() / "tpy"])
    for source in ("x = 1\n", "y = 2\n"):
        success, output = session._try_compile_and_run(source, maybe_auto_print=False)
        assert not success
        [error] = [line for line in output.splitlines() if "error" in line]
        assert error.startswith("repl:") and error.endswith(_NOT_SUPPORTED)
        assert "Traceback" not in output
    # The line the REPL adds to the input is not the user's.
    for source, where in (("import math\n", "repl:1"), ("# nothing\n", "repl")):
        _success, output = session._try_compile_and_run(source, maybe_auto_print=False)
        assert output == f"{where}: {_NOT_SUPPORTED}\n"
    assert not list(session.temp_dir.rglob("*.?pp"))
