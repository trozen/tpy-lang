"""A diagnostic names its source the way the caller names a module's: a
frontend plugin's diagnostic, whose location carries the DSL file, goes
through the same `source_name` as a Python module's; with `-c` only the
entry module is `<stdin>`, an imported one keeps its relative path."""

import sys
from pathlib import Path
from types import SimpleNamespace

from .cli import main_tpyc
from .diagnostics import (Diagnostic, DiagnosticLevel, format_diagnostics,
                          insert_in_source_order)
from .parse.nodes import SourceLocation
from .sema.name_alloc import NameAllocator


def test_a_plugin_source_is_named_as_a_module_source() -> None:
    plugin_diag = Diagnostic(DiagnosticLevel.ERROR, "bad unit",
                             SourceLocation(line=3, file="/src/units/unit.pas"))
    module_diag = Diagnostic(DiagnosticLevel.WARNING, "a warning",
                             SourceLocation(line=5))
    compiler = SimpleNamespace(diagnostics=[plugin_diag])
    module = SimpleNamespace(path=Path("/src/main.py"),
                             analyzer=SimpleNamespace(
                                 diagnostics=[module_diag],
                                 name_allocator=NameAllocator()))

    def source_name(path: Path) -> str:
        return f"rel/{path.name}"

    lines = [line for _d, line in format_diagnostics(
        compiler, [module], source_name=source_name)]
    assert lines == ["rel/unit.pas:3: error: bad unit",
                     "rel/main.py:5: warning: a warning"]
    # Without a caller's spelling both take the base name.
    lines = [line for _d, line in format_diagnostics(compiler, [module])]
    assert lines == ["unit.pas:3: error: bad unit",
                     "main.py:5: warning: a warning"]


_HELPER = """\
class P:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def h(o: P | None) -> int:
    return o.v
"""

_ENTRY = """\
import helper


def g(o: helper.P | None) -> int:
    return o.v
"""

_NONE_ACCESS = "warning: Potential None access on optional value"


def test_with_c_only_the_entry_is_stdin(tmp_path, monkeypatch, capsys) -> None:
    (tmp_path / "helper.py").write_text(_HELPER)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["tpyc", "-c", _ENTRY, "--dump-code"])
    assert main_tpyc() == 1
    err = capsys.readouterr().err
    assert f"helper.py:9: {_NONE_ACCESS}" in err, err
    assert f"<stdin>:5: {_NONE_ACCESS}" in err, err
    assert [line for line in err.splitlines() if "error" in line] == [
        "<stdin>:4: error: compiling an Optional is not supported yet",
        "helper.py:8: error: compiling an Optional is not supported yet"]


def test_a_later_phase_warning_lands_in_source_order() -> None:
    def warning(line: int, text: str) -> Diagnostic:
        return Diagnostic(DiagnosticLevel.WARNING, text, SourceLocation(line))

    diagnostics = [warning(3, "a"), warning(9, "c")]
    insert_in_source_order(diagnostics, warning(5, "b"))
    insert_in_source_order(diagnostics, warning(12, "d"))
    insert_in_source_order(diagnostics, Diagnostic(DiagnosticLevel.WARNING, "e"))
    assert [d.message for d in diagnostics] == ["a", "b", "c", "d", "e"]
