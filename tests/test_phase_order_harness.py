"""The test harness prints with the very verdicts MIR produced and its
warning report read (`Compiler.mir_verdicts`, `tpyc/test_phase_order.py`
pins the build's side)."""

from pathlib import Path

import pytest

import conftest
from tpyc.codegen_cpp.generator import CodeGenerator
from tpyc.compiler import Compiler

_SOURCE = """\
from typing import overload
from tpy import auto_readonly, int32


class Box:
    value: int32

    def __init__(self) -> None:
        self.value = 0

    @auto_readonly
    def get(self) -> int32:
        return self.value


@overload
def ov(x: int32) -> int32: ...
@overload
def ov(x: str) -> str: ...
def ov(x: int32 | str) -> int32 | str:
    return x


print(Box().get(), ov(1))
"""


def test_the_harness_prints_with_the_verdicts_its_warnings_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src" / "main.py"
    src.parent.mkdir()
    src.write_text(_SOURCE)
    printed: dict = {}
    reported: list = []
    print_, report = CodeGenerator.print_module, Compiler.report_mir_warnings

    def printing(self, analyzed):
        printed[analyzed.lowered.module_name] = analyzed
        return print_(self, analyzed)

    def reporting(self, collected, *args, **kwargs):
        reported.append(kwargs.get("analyzed"))
        return report(self, collected, *args, **kwargs)

    monkeypatch.setattr(CodeGenerator, "print_module", printing)
    monkeypatch.setattr(Compiler, "report_mir_warnings", reporting)
    result = conftest.compile_with_diagnostics(src, tmp_path / "out")
    assert result.success, result.diagnostics
    main = printed["main"]
    # The harness certifies storage, as the annotations read it.
    assert all(v.storage is not None for v in main.verdicts if v.function is not None)
    clones = [tf for f, tf in main.lowered.thir_functions.items() if f.name == "get"]
    pair = [main.verdict_of(tf) for tf in clones]
    assert len(pair) == 2 and pair[0] is not pair[1]
    assert all(any(v is row for row in main.verdicts) for v in pair)
    # The overload stubs keep their rows, as `mir.txt` lists them.
    stubs = [v for v in main.verdicts if v.name == "ov" and v.function is None]
    assert stubs and all(f"main::{v.body.declaration}: {v.describe()}" in result.mir_text
                         for v in stubs)
    [analyzed] = reported
    pairs = analyzed[main.lowered.inputs.module]
    rows = [v for v in main.verdicts if v.analyses is not None]
    assert len(pairs) == len(rows)
    assert all(f is v.function and a is v.analyses for (f, a), v in zip(pairs, rows))


def test_the_harness_lowers_its_modules_in_dependency_order(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A regenerated library module lowers before the case's modules that
    # import it, in the order the program compiled.
    src = tmp_path / "src" / "main.py"
    src.parent.mkdir()
    src.write_text("from tplib.box import Box\n"
                   "import helper\n"
                   "print(Box(helper.n()).get())\n")
    (src.parent / "helper.py").write_text(
        "from tpy import int32\n"
        "from tplib.box import Box\n"
        "def n() -> int32:\n"
        "    return Box(1).get()\n")
    compiled: list[list[str]] = []
    emitted: list[list[str]] = []
    compile_, emit = Compiler.compile, Compiler.emit_program

    def compiling(self, *args, **kwargs):
        modules = compile_(self, *args, **kwargs)
        compiled.append([m.name for m in modules])
        return modules

    def emitting(self, modules, *args, **kwargs):
        modules = list(modules)
        emitted.append([m.name for m in modules])
        return emit(self, modules, *args, **kwargs)

    monkeypatch.setattr(Compiler, "compile", compiling)
    monkeypatch.setattr(Compiler, "emit_program", emitting)
    result = conftest.compile_with_diagnostics(
        src, tmp_path / "out", snapshot_lib_modules=frozenset({"tplib.box"}))
    assert result.success, result.diagnostics
    [order], [lowered] = compiled, emitted
    assert {"tplib.box", "helper", "main"} <= set(lowered)
    assert lowered == [name for name in order if name in lowered]
    assert lowered.index("tplib.box") < lowered.index("helper")
