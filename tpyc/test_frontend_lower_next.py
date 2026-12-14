"""A `__next__` method a plugin lowers from the frontend IR carries the
implicit `@error_return(StopIteration)` a parsed one does, so it raises
`StopIteration` and drives a `for` the same way; an IR `raise <name>` is
the parser's `raise E`, whether the name is a class or a variable.
"""

from pathlib import Path

import pytest

from tpyc import get_lib_dir
from tpyc.compiler import CompiledModule, Compiler
from tpyc.diagnostics import DiagnosticLevel, SemanticError
from tpyc.frontend_ir.nodes import (
    Attr, AugAssign, BinOpKind, Call, CmpOpKind, Compare, Expr, Field,
    FromImport, FrontendModule, Function, If, ImportName, IntLit, Loc, Name,
    NamedType, Param, Raise, Record, Return)
from tpyc.parse.nodes import TpyName, TpyRaise
from tpyc.frontend_plugin import (
    FrontendOutput, FrontendPlugin, FrontendRegistry, WorkspaceContext)

I32 = NamedType(name="int32")
SELF = Name(ident="self")


def _counter(raise_value: Expr | None) -> Record:
    """`Counter` with `__iter__` returning self and a `__next__` counting
    `n` up to `limit`; `raise_value` is the operand of its exhaustion
    `raise` (None: a `__next__` that never raises)."""
    self_t = NamedType(name="Counter")
    self_p = Param(name="self", type=self_t)
    step = (
        AugAssign(target=Attr(target=SELF, ident="n"), op=BinOpKind.ADD,
                  value=IntLit(value=1)),
        Return(value=Attr(target=SELF, ident="n")),
    )
    if raise_value is not None:
        step = (If(cond=Compare(lhs=Attr(target=SELF, ident="n"),
                                ops=(CmpOpKind.GE,),
                                comparators=(Attr(target=SELF, ident="limit"),)),
                   then_body=(Raise(value=raise_value),)),) + step
    return Record(
        name="Counter",
        fields=(Field(name="n", type=I32), Field(name="limit", type=I32)),
        methods=(
            Function(name="__iter__", is_method=True, params=(self_p,),
                     return_type=self_t, body=(Return(value=SELF),)),
            Function(name="__next__", is_method=True, params=(self_p,),
                     return_type=I32, body=step),
        ))


def _free_next() -> Function:
    return Function(name="__next__", params=(Param(name="x", type=I32),),
                    return_type=I32, body=(Return(value=Name(ident="x")),))


class _Plugin(FrontendPlugin):
    """Claims `.itp`; emits `plug.<stem>` holding `records` / `functions`."""

    name = "itp"
    extensions = (".itp",)
    records: tuple[Record, ...] = ()
    functions: tuple[Function, ...] = ()

    def parse(self, ctx: WorkspaceContext, module_name: str,
              file_path: Path) -> FrontendOutput:
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="itp",
            imports=(FromImport(module="tpy", names=(ImportName("int32", "int32"),)),),
            records=self.records, functions=self.functions))

    def module_name(self, search_dirs: list[Path], path: Path) -> str:
        return f"plug.{path.stem}"

    def resolve_module(self, search_dirs: list[Path], dotted_name: str) -> Path | None:
        if not dotted_name.startswith("plug."):
            return None
        for d in search_dirs:
            cand = d / f"{dotted_name.split('.')[-1]}.itp"
            if cand.is_file():
                return cand
        return None


def _compile_modules(tmp_path: Path, main: str,
                     records: tuple[Record, ...] = (),
                     functions: tuple[Function, ...] = ()) -> list[CompiledModule]:
    (tmp_path / "lib.itp").write_text("")
    (tmp_path / "main.py").write_text(main)
    plugin = _Plugin({})
    plugin.records = records
    plugin.functions = functions
    reg = FrontendRegistry()
    reg.register(plugin)
    return Compiler(tmp_path / "main.py", lib_dirs=[get_lib_dir() / "tpy"],
                    frontend_registry=reg).compile()


def _compile(tmp_path: Path, main: str,
             records: tuple[Record, ...] = (),
             functions: tuple[Function, ...] = ()) -> CompiledModule:
    modules = _compile_modules(tmp_path, main, records, functions)
    diags = [d for m in modules if m.analyzer is not None
             for d in m.analyzer.diagnostics]
    assert not [d for d in diags if d.level == DiagnosticLevel.ERROR], diags
    return next(m for m in modules if m.name == "plug.lib")


WALK = (
    "from plug.lib import Counter\n"
    "def walk(it: Counter) -> None:\n"
    "    for v in it:\n"
    "        print(v)\n")


@pytest.mark.parametrize("raise_value", [
    # `raise StopIteration()`
    Call(callee=Name(ident="StopIteration")),
    # `raise StopIteration`: the bare class, instantiated at the raise
    Name(ident="StopIteration"),
], ids=["call", "bare"])
def test_ir_next_raising_stop_iteration_drives_for(tmp_path: Path,
                                                   raise_value: Expr) -> None:
    lib = _compile(tmp_path, WALK, records=(_counter(raise_value),))
    info, = lib.analyzer.registry.get_record("Counter").methods["__next__"]
    assert info.error_return_type == "builtins.StopIteration"
    node = next(m for m in lib.ast.records[0].methods if m.name == "__next__")
    assert node.error_return == "builtins.StopIteration"


def test_ir_next_without_raise_is_an_iterator_step(tmp_path: Path) -> None:
    # The iterator step is the `__next__` whose error return is StopIteration.
    lib = _compile(tmp_path, WALK, records=(_counter(None),))
    info, = lib.analyzer.registry.get_record("Counter").methods["__next__"]
    assert info.error_return_type == "builtins.StopIteration"


def test_ir_free_function_named_next_has_no_error_return(tmp_path: Path) -> None:
    lib = _compile(tmp_path, "from plug.lib import __next__\nprint(__next__(1))\n",
                   functions=(_free_next(),))
    info, = lib.analyzer.registry.get_function("__next__")
    assert info.error_return_type is None
    assert lib.ast.functions[0].error_return is None


def _fail(raise_value: Expr, params: tuple[Param, ...] = (),
          loc: Loc | None = None) -> Function:
    return Function(name="fail", params=params,
                    body=(Raise(value=raise_value, loc=loc),))


def test_ir_raise_bound_variable_reraises_it(tmp_path: Path) -> None:
    # `raise e` over a parameter: sema reads the name as the variable.
    lib = _compile(tmp_path, "from plug.lib import fail\n",
                   functions=(_fail(Name(ident="e"), params=(
                       Param(name="e", type=NamedType(name="ValueError")),)),))
    stmt, = lib.ast.functions[0].body
    assert isinstance(stmt, TpyRaise) and stmt.exception_type is None
    assert isinstance(stmt.raise_expr, TpyName) and stmt.raise_expr.name == "e"


def test_ir_raise_undefined_name_reported_at_the_raise(tmp_path: Path) -> None:
    # As for the parsed `raise missing`: the raise statement's location.
    lib_path = tmp_path / "lib.itp"
    stmt_loc = Loc(lib_path, 2, 1, 2, 5, "itp")
    name_loc = Loc(lib_path, 3, 5, 3, 11, "itp")
    with pytest.raises(SemanticError) as exc:
        _compile_modules(tmp_path, "from plug.lib import fail\n",
                         functions=(_fail(Name(ident="missing", loc=name_loc),
                                          loc=stmt_loc),))
    assert "missing" in str(exc.value)
    assert exc.value.loc is not None and exc.value.loc.line == 2


def test_ir_unlocated_raise_reported_at_its_operand(tmp_path: Path) -> None:
    # A raise the IR leaves unlocated falls back to its operand's location.
    name_loc = Loc(tmp_path / "lib.itp", 3, 5, 3, 11, "itp")
    with pytest.raises(SemanticError) as exc:
        _compile_modules(tmp_path, "from plug.lib import fail\n",
                         functions=(_fail(Name(ident="missing", loc=name_loc)),))
    assert "missing" in str(exc.value)
    assert exc.value.loc is not None and exc.value.loc.line == 3
