"""`tpyc --inspect`: one file, its path on stdout, the status of the compile."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tpyc import cli

_LIBRARY = ["--no-stdlib", "-L", str(Path(__file__).parents[1] / "tests" / "new_thir" / "lib")]
_WORKS = "from tpy import int32\ndef f(n: int32) -> int32:\n    return n\nx = f(1)\n"
_REFUSED = "class A:\n    pass\n\nclass B:\n    pass\n"


@pytest.fixture
def run(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    # Nothing is built, so no C++ compiler is looked for.
    monkeypatch.setattr(cli, "_resolve_cpp_config", None)

    def call(source: str, *argv: str, main=cli.main_tpyc) -> tuple[int, str, str]:
        (tmp_path / "prog.py").write_text(source)
        monkeypatch.setattr(sys, "argv", ["tpyc", "--inspect", *_LIBRARY, *argv])
        # For a process of its own it stays where --inspect points it.
        stdout = os.dup(1)
        try:
            rc = main()
        finally:
            os.dup2(stdout, 1)
            os.close(stdout)
        return rc, *capfd.readouterr()
    return call


def _files(tmp_path: Path) -> list[str]:
    return sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())


@pytest.mark.parametrize("main", [cli.main_tpyc, cli.main_tpy], ids=["tpyc", "tpy"])
def test_a_program_is_recorded_not_emitted(main, run, tmp_path) -> None:
    rc, out, err = run(_WORKS, "prog.py", main=main)
    path = tmp_path / "__tpyc__" / "prog.d" / "inspect" / "program.json"
    assert (rc, out) == (0, f"{path}\n") and "error" not in err and "analyzed" not in err
    assert json.loads(path.read_text())["errors"] == []
    assert _files(tmp_path) == ["__tpyc__/prog.d/inspect/program.json", "prog.py"]


def test_a_refused_program_is_recorded_and_reported(run, tmp_path) -> None:
    rc, out, err = run(_REFUSED, "prog.py", "-o", "out")
    assert (rc, out) == (1, f"{tmp_path / 'out' / 'inspect' / 'program.json'}\n")
    assert [x for x in err.splitlines() if "error" in x] == [
        f"prog.py:{n}: error: compiling a class without __init__ is not supported yet"
            for n in (1, 4)]
    assert [e["line"] for e in json.loads(Path(out.strip()).read_text())["errors"]] == [1, 4]


def test_an_error_of_the_front_end_records_nothing(run, tmp_path) -> None:
    rc, out, err = run("x: int = 'no'\n", "prog.py")
    assert (rc, out) == (1, "") and "prog.py:1: error:" in err
    assert _files(tmp_path) == ["prog.py"]


_MACRO = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro
@call_macro
def note(ctx, value):
    print("notes.txt")
    return value.expr
"""
_PLUGIN = """\
import atexit
import subprocess
from tpyc.frontend_ir.nodes import FrontendModule
from tpyc.frontend_plugin import FrontendOutput, FrontendPlugin

class PLUGIN(FrontendPlugin):
    name = "dsl"
    extensions = (".dsl",)

    def library_paths(self):
        print("notes.txt")
        atexit.register(print, "notes.txt")
        return ()

    def parse(self, ctx, module_name, file_path):
        subprocess.run(["echo", "notes.txt"], check=True)
        return FrontendOutput(FrontendModule(qname=module_name, source_language="dsl"))
"""


@pytest.mark.parametrize("name, source, status, printed", [
    ("prog.py", "from m import note\nx = note(1)\n", 0, 1),
    ("prog.py", "from m import note\nx = note(1)\ny: int = 'no'\n", 1, 1),
    ("prog.dsl", "", 0, 3),
    ("prog.py", "y: int = 'no'\n", 1, 2)],
    ids=["macro", "macro, error", "plugin", "plugin, error"])
def test_what_others_print_is_no_recording(name, source, status, printed, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "notes.txt").touch()
    (tmp_path / "m.py").write_text(_MACRO)
    (tmp_path / "plugin.py").write_text(_PLUGIN)
    (tmp_path / name).write_text(source)
    plugin = ["--dsl-plugin", "./plugin.py"] if printed > 1 else []
    done = subprocess.run([sys.executable, "-m", "tpyc", "--inspect", name, *plugin, *_LIBRARY],
                          capture_output=True, text=True)
    path = tmp_path / "__tpyc__" / "prog.d" / "inspect" / "program.json"
    assert (done.returncode, done.stdout) == (status, "" if status else f"{path}\n")
    assert done.stderr.count("notes.txt\n") == printed


def test_the_last_compile_is_the_one_recorded(run, tmp_path) -> None:
    run(_REFUSED, "prog.py")
    _rc, out, _err = run(_WORKS, "prog.py")
    assert json.loads(Path(out.strip()).read_text())["errors"] == []
    assert _files(tmp_path) == ["__tpyc__/prog.d/inspect/program.json", "prog.py"]


@pytest.mark.parametrize("argv", [
    ["--build"], ["--exec"], ["--repl"], ["--dump-code"], ["--dump-thir"], ["--dump-mir"],
    ["--dump-facts"], ["--dump-facts-filter", "x"], ["--explain-fact", "x.y"],
    ["--explain-send", "int"], ["--explain-sync", "int"]], ids=lambda argv: argv[0])
def test_it_is_the_only_action(argv, run, capfd) -> None:
    with pytest.raises(SystemExit) as error:
        run(_WORKS, "prog.py", *argv)
    assert error.value.code == 2
    assert "--inspect cannot be combined" in capfd.readouterr().err


def test_a_program_without_a_file_needs_a_place(run, tmp_path, capfd, monkeypatch) -> None:
    with pytest.raises(SystemExit) as error:
        run("", "-c", _WORKS)
    assert error.value.code == 2 and "needs -o" in capfd.readouterr().err
    # Said before it waits for the program.
    monkeypatch.setattr("sys.stdin", None)
    with pytest.raises(SystemExit) as error:
        run("", "-")
    assert error.value.code == 2 and "needs -o" in capfd.readouterr().err
    rc, out, _err = run("", "-c", _WORKS, "-o", "out")
    assert (rc, out) == (0, f"{tmp_path / 'out' / 'inspect' / 'program.json'}\n")
