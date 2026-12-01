"""Lowering threads a frontend-IR `Record.base` into `TpyRecord.bases`, so a
plugin-emitted subclass inherits the base's fields/methods the same way a
parser-produced `class D(B)` does.
"""

from pathlib import Path

from tpyc import get_lib_dir
from tpyc.compiler import Compiler
from tpyc.diagnostics import DiagnosticLevel
from tpyc.frontend_ir.lower import lower_module
from tpyc.frontend_ir.nodes import (
    Decorator, Field, FromImport, FrontendModule, Function, ImportName, NamedType,
    Param, Record)
from tpyc.frontend_plugin import (
    FrontendOutput, FrontendPlugin, FrontendRegistry, WorkspaceContext)
from tpyc.parse.nodes import FunctionLinkage
from tpyc.typesys import is_binding


def _lower_records(*records: Record):
    fm = FrontendModule(qname="testmod", records=records)
    return lower_module(fm, "testplugin")


def _by_name(module, name: str):
    return next(r for r in module.records if r.name == name)


def test_record_base_threads_into_bases():
    base = Record(name="Base", fields=(
        Field(name="Id", type=NamedType(name="int32")),))
    derived = Record(name="Derived", base=NamedType(name="Base"), fields=(
        Field(name="Extra", type=NamedType(name="int32")),))
    res = _lower_records(base, derived)
    assert res.module is not None
    d = _by_name(res.module, "Derived")
    assert len(d.bases) == 1
    assert getattr(d.bases[0], "name", None) == "Base"


def test_record_without_base_has_no_bases():
    res = _lower_records(Record(name="Plain", fields=(
        Field(name="X", type=NamedType(name="int32")),)))
    assert res.module is not None
    assert _by_name(res.module, "Plain").bases == []


def test_record_with_unlowerable_base_emits_diag():
    # A base whose type can't be lowered makes `_lower_record` bail (return
    # None, None), aborting the lowering with an IR-invalid diagnostic -- the
    # failure surfaces rather than being swallowed into an empty `bases`.
    bad = Record(name="Bad", base=NamedType(name="Base", args=(object(),)),
                 fields=(Field(name="X", type=NamedType(name="int32")),))
    res = _lower_records(bad)
    assert res.module is None
    assert res.diagnostics


# --- a native record's undecorated method (binding_linkage) ----------------

def _native_picker() -> tuple[Record, Record]:
    node = Record(name="Node", fields=(Field(name="v", type=NamedType(name="int32")),),
                  decorators=(Decorator(name="tpy.native"),))
    picker = Record(name="Picker", decorators=(Decorator(name="tpy.native"),), methods=(
        # undecorated, as a method of a source `@native class` may be
        Function(name="pick", is_method=True,
                 params=(Param(name="self", type=NamedType(name="Picker")),
                         Param(name="other", type=NamedType(name="Node"))),
                 return_type=NamedType(name="Node")),))
    return node, picker


def test_native_record_method_lowers_as_a_binding() -> None:
    res = _lower_records(*_native_picker())
    assert res.module is not None, res.diagnostics
    pick, = _by_name(res.module, "Picker").methods
    assert pick.linkage is FunctionLinkage.NATIVE and is_binding(pick)


class _NativePlugin(FrontendPlugin):
    """Claims `.nat`; emits `plug.<stem>` with the native `Node` / `Picker`
    records above."""

    name = "nat"
    extensions = (".nat",)

    def parse(self, ctx: WorkspaceContext, module_name: str,
              file_path: Path) -> FrontendOutput:
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="nat",
            imports=(FromImport(module="tpy", names=(ImportName("int32", "int32"),)),),
            records=_native_picker()))

    def module_name(self, search_dirs: list[Path], path: Path) -> str:
        return f"plug.{path.stem}"

    def resolve_module(self, search_dirs: list[Path], dotted_name: str) -> Path | None:
        if not dotted_name.startswith("plug."):
            return None
        for d in search_dirs:
            cand = d / f"{dotted_name.split('.')[-1]}.nat"
            if cand.is_file():
                return cand
        return None


def test_plugin_native_method_lends_as_the_parsed_one(tmp_path: Path) -> None:
    # The parser's `@native class Picker: def pick(self, other: Node) -> Node`
    # warns the temporary argument the result may point into; the same record
    # lowered by a plugin warns it too.
    (tmp_path / "lib.nat").write_text("")
    (tmp_path / "main.py").write_text(
        "from plug.lib import Node, Picker\n"
        "def main() -> None:\n"
        "    p = Picker()\n"
        "    t = p.pick(Node(2))\n"
        "    print(t.v)\n"
        "main()\n")
    reg = FrontendRegistry()
    reg.register(_NativePlugin({}))
    compiler = Compiler(tmp_path / "main.py", lib_dirs=[get_lib_dir() / "tpy"],
                        frontend_registry=reg)
    modules = compiler.compile()
    diags = [d for m in modules if m.analyzer is not None
             for d in m.analyzer.diagnostics]
    assert not [d for d in diags if d.level == DiagnosticLevel.ERROR], diags
    assert any(d.level == DiagnosticLevel.WARNING
               and "Result borrows from temporary argument 'other'" in d.message
               for d in diags), diags
