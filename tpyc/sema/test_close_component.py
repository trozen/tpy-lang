"""The import-component close (`close_component`): every eager macro runs
there, and the facts decided on the expanded tree are published at the
`expanded` seal, before any body is analyzed. Ratchets keep the phase order
in one place."""

import ast
from pathlib import Path

import pytest

from .. import get_lib_dir
from ..codegen_cpp import CodeGenError
from ..codegen_cpp.context import ThirRejectError
from ..compiler import CompileError, Compiler
from ..diagnostics import Scope, SemanticError, format_diagnostics
from ..facts import FactNotFinal, is_published
from ..facts.testing import publish_for_test
from ..frontend_ir.decorators import DecoratorEntry, DecoratorRoute
from ..frontend_ir.nodes import (Attr, Call, Decorator, ExprStmt, FromImport,
                                 FrontendModule, Function, ImportName, IntLit,
                                 Loc, Name, NamedType, Return, TypeTypeArg,
                                 VarDecl)
from ..frontend_plugin import FrontendOutput, FrontendPlugin, FrontendRegistry
from ..macro_api import ast as macro_ast
from ..parse.nodes import (OverloadForm, TpyCall, TpyCoerce, TpyExprStmt,
                           TpyFunction, TpyMethodCall, TpyName, TpyNestedDef,
                           TpyReturn, TpyStmt, TpyWith, fresh_def)
from ..typesys import FunctionInfo, RecordInfo, TypeRegistry
from .analyzer import SemanticAnalyzer
from .registration import TypeRegistrar
from .context import SemanticContext

_LIB_DIRS = [get_lib_dir() / "tpy"]
_TPYC = Path(__file__).resolve().parent.parent

_BUILDER_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, types)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def finish(self, ctx, args):\n"
    "        ctx.emit_record('Made', [('a', types.int32)], [])\n"
    "        name = ctx.emit_function('made_fn', [], types.int32,\n"
    "                                 [ast.return_(ast.int_lit(0))])\n"
    "        ctx.replace_call(name, MacroArgs())\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_MAIN = (
    "from tpy import int32\n"
    "from bmac import Make\n"
    "\n"
    "\n"
    "class Written:\n"
    "    a: int32\n"
    "    b: int32\n"
    "\n"
    "    def __init__(self) -> None:\n"
    "        self.b = 1\n"
    "        self.a = 2\n"
    "\n"
    "\n"
    "def build() -> int32:\n"
    "    m = Make()\n"
    "    r = m.finish()\n"
    "    return r\n"
    "\n"
    "\n"
    "print(Written().a, Made(3).a)\n")


def _compile(tmp_path: Path, files: dict[str, str]) -> Compiler:
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    return compiler


def _records(compiler: Compiler, module: str) -> list[RecordInfo]:
    compiled = compiler.modules[module]
    assert compiled.analyzer is not None
    registry = compiled.analyzer.ctx.registry
    out = []
    for record in compiled.ast.all_records():
        info = registry.get_record(record.name)
        assert info is not None, record.name
        out.append(info)
    return out


def test_every_written_and_emitted_record_has_its_member_order(tmp_path):
    compiler = _compile(tmp_path, {"bmac.py": _BUILDER_MAC, "main.py": _MAIN})
    infos = {info.name: info for info in _records(compiler, "main")}
    assert set(infos) >= {"Written", "Made"}
    for info in infos.values():
        assert is_published(info, RecordInfo.emitted_member_order), info.name
    assert [f.name for f in infos["Written"].emitted_fields()] == ["b", "a"]


def test_member_order_read_during_expansion_is_not_final(tmp_path, monkeypatch):
    seen: list[str] = []
    expand = SemanticAnalyzer.expand_bodies

    def reading_expand(self, module):
        if self.ctx.module_name == "__main__":
            info = self.ctx.registry.get_record("Written")
            with pytest.raises(FactNotFinal, match="emitted_member_order"):
                info.emitted_fields()
            seen.append("read")
        expand(self, module)

    monkeypatch.setattr(SemanticAnalyzer, "expand_bodies", reading_expand)
    _compile(tmp_path, {"bmac.py": _BUILDER_MAC, "main.py": _MAIN})
    assert seen == ["read"]


def test_cycle_member_reads_peer_member_order_before_bodies(tmp_path, monkeypatch):
    # Each close step runs for every member before the next: when the first
    # member of a <-> b starts analyzing code, the peer's order is final.
    files = {
        "a.py": (
            "import b\n"
            "from tpy import int32\n"
            "\n"
            "\n"
            "def total() -> int32:\n"
            "    r = b.R()\n"
            "    return r.x + r.y\n"),
        "b.py": (
            "import a\n"
            "from tpy import int32\n"
            "\n"
            "\n"
            "class R:\n"
            "    x: int32\n"
            "    y: int32\n"
            "\n"
            "    def __init__(self) -> None:\n"
            "        self.y = 1\n"
            "        self.x = 2\n"),
        "main.py": "import a\nprint(a.total())\n",
    }
    orders: list[list[str]] = []
    analyzers: dict[str, SemanticAnalyzer] = {}
    publish = SemanticAnalyzer.publish_body_facts
    level = SemanticAnalyzer.analyze_module_level

    def keeping_publish(self, module):
        analyzers[self.ctx.module_name] = self
        publish(self, module)

    def reading_level(self, module):
        if self.ctx.module_name == "a":
            peer = analyzers["b"].ctx.registry.get_record("R")
            orders.append([f.name for f in peer.emitted_fields()])
        level(self, module)

    monkeypatch.setattr(SemanticAnalyzer, "publish_body_facts", keeping_publish)
    monkeypatch.setattr(SemanticAnalyzer, "analyze_module_level", reading_level)
    _compile(tmp_path, files)
    assert orders == [["y", "x"]]


_PARENT_INIT = (
    "from tpy import int32, ReturnException, Own\n"
    "{imports}\n"
    "\n"
    "\n"
    "def text() -> str:\n"
    "    return 'failed'\n"
    "\n"
    "\n"
    "{extra}\n"
    "\n"
    "\n"
    "class Failed(Exception, ReturnException):\n"
    "    code: int32\n"
    "    message: str\n"
    "\n"
    "    def __init__(self) -> None:\n"
    "        {call}\n"
    "        self.code = 7\n"
    "\n"
    "\n"
    "print(Failed().code)\n")

_USER_SUPER = (
    "class Thing:\n"
    "    def __init__(self, t: str) -> None:\n"
    "        pass\n"
    "\n"
    "\n"
    "def super() -> Own[Thing]:\n"
    "    return Thing('x')")


@pytest.mark.parametrize("imports, extra, call, order", [
    ("", "", "super().__init__(text())", ["message", "code"]),
    ("import builtins", "", "builtins.Exception.__init__(self, text())",
     ["message", "code"]),
    ("import builtins as b", "", "b.Exception.__init__(self, text())",
     ["message", "code"]),
    ("from builtins import Exception as Parent", "",
     "Parent.__init__(self, text())", ["message", "code"]),
    # A module-level `super` shadows the builtin: no parent call.
    ("", _USER_SUPER, "super().__init__(text())", ["code", "message"]),
], ids=["super", "qualified", "module_alias", "name_alias", "user_super"])
def test_parent_init_call_is_resolved_through_the_scope(
        tmp_path, imports, extra, call, order):
    main = _PARENT_INIT.format(imports=imports, extra=extra, call=call)
    compiler = _compile(tmp_path, {"main.py": main})
    infos = {info.name: info for info in _records(compiler, "main")}
    assert [f.name for f in infos["Failed"].emitted_fields()] == order



def test_super_proxy_parent_init_is_located(tmp_path):
    # `super()` bound to a local is not a parent call: the later
    # `parent.__init__()` is refused at its line, not by an internal error.
    main = (
        "class A:\n"
        "    value: int\n"
        "\n"
        "    def __init__(self) -> None:\n"
        "        self.value = 7\n"
        "\n"
        "\n"
        "class B(A):\n"
        "    def __init__(self) -> None:\n"
        "        parent = super()\n"
        "        parent.__init__()\n"
        "\n"
        "\n"
        "print(B().value)\n")
    with pytest.raises(SemanticError,
                       match="must be the first statement") as err:
        _compile(tmp_path, {"main.py": main})
    assert err.value.loc is not None and err.value.loc.line == 11

def test_codegen_time_error_names_its_module(tmp_path, monkeypatch):
    # A semantic error raised while `defs` is emitted, with no location
    # of its own, is reported against `defs`.
    files = {
        "defs.py": (
            "from tpy import int32\n"
            "\n"
            "\n"
            "class C:\n"
            "    a: int32\n"
            "\n"
            "    def __init__(self) -> None:\n"
            "        self.a = 1\n"),
        "main.py": "from defs import C\nprint(C().a)\n",
    }
    compiler = _compile(tmp_path, files)

    def refuse(ctor, **kwargs):
        raise SemanticError("refused while emitting", None)

    monkeypatch.setattr("tpyc.thir.lower.functions.validate_constructor", refuse)
    with pytest.raises(SemanticError, match="refused while emitting") as err:
        compiler.generate_code_to_strings(compiler.modules["defs"])
    assert err.value.filename is not None
    assert Path(err.value.filename).name == "defs.py"


# Its frame would store itself by value, which codegen refuses.
_SELF_AWAIT = (
    "import asyncio\n"
    "from tpy import int32\n"
    "\n"
    "\n"
    "async def f(n: int32) -> int32:\n"
    "    if n <= 0:\n"
    "        return 0\n"
    "    await asyncio.sleep(0)\n"
    "    return await f(n - 1)\n")


def test_codegen_error_names_its_module(tmp_path):
    files = {"defs.py": _SELF_AWAIT, "main.py": "import defs\n"}
    compiler = _compile(tmp_path, files)
    with pytest.raises(CodeGenError, match="recursive coroutine") as err:
        compiler.generate_code_to_strings(compiler.modules["defs"])
    assert err.value.filename is not None
    assert Path(err.value.filename).name == "defs.py"


def test_codegen_error_in_the_entry_point_keeps_its_filename(tmp_path):
    # The caller names the entry point in the spelling it chooses.
    compiler = _compile(tmp_path, {"main.py": _SELF_AWAIT})
    with pytest.raises(CodeGenError, match="recursive coroutine") as err:
        compiler.generate_code_to_strings(compiler.modules["main"])
    assert err.value.filename is None


def test_extension_glue_error_names_its_module(tmp_path):
    # The glue is emitted after the module's own sources; its refusal of a
    # dotted ext module name must still name the imported module's file.
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    files = {
        "pkg/bind.py": (
            "__tpy__ = {'mod': 'ext'}\n"
            "from tpy import int32\n"
            "\n"
            "\n"
            "def sample() -> int32:\n"
            "    return 7\n"),
        "main.py": "import pkg.bind\n",
    }
    compiler = _compile(tmp_path, files)
    with pytest.raises(CodeGenError, match="not a valid CPython module") as err:
        compiler.generate_module_sources(compiler.modules["pkg.bind"])
    assert err.value.filename is not None
    assert Path(err.value.filename).name == "bind.py"


def test_thir_reject_names_its_module(tmp_path):
    files = {
        "defs.py": (
            "from tpy import int32\n"
            "\n"
            "\n"
            "def count() -> int32:\n"
            "    rs = [range(3), range(1, 5, 2)]\n"
            "    return len(rs)\n"),
        "main.py": "import defs\nprint(defs.count())\n",
    }
    compiler = _compile(tmp_path, files)
    with pytest.raises(ThirRejectError) as err:
        compiler.generate_module_sources(compiler.modules["defs"])
    assert err.value.filename is not None
    assert Path(err.value.filename).name == "defs.py"


def test_failed_compile_reports_a_clone_diagnostic_once(tmp_path):
    # `Reader.get` is analyzed once per `@auto_readonly` clone; the cycle's
    # completeness error then stops the compile.
    files = {
        "h.py": (
            "class Hold[T]:\n"
            "    value: T\n"
            "\n"
            "    def __init__(self, value: T) -> None:\n"
            "        self.value = value\n"),
        "a.py": (
            "from tpy import int32\n"
            "import b\n"
            "import h\n"
            "\n"
            "\n"
            "class A(h.Hold[b.Item]):\n"
            "    def __init__(self, x: b.Item) -> None:\n"
            "        super().__init__(x)\n"
            "\n"
            "\n"
            "def run() -> int32:\n"
            "    return A(b.Item(4)).value.n\n"),
        "b.py": (
            "from tpy import auto_readonly, int32\n"
            "import a\n"
            "\n"
            "\n"
            "class Item:\n"
            "    def __init__(self, n: int32) -> None:\n"
            "        self.n = n\n"
            "\n"
            "\n"
            "def back() -> int32:\n"
            "    return a.run()\n"
            "\n"
            "\n"
            "class Reader:\n"
            "    n: int32\n"
            "\n"
            "    @auto_readonly\n"
            "    def get(self) -> int32:\n"
            "        if self.n < 0:\n"
            "            raise ValueError('neg') from None\n"
            "        return self.n\n"),
        "main.py": "import a\nprint(a.run())\n",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(CompileError, match="Cyclic import"):
        compiler.compile()
    reported = _reported(compiler, "from None")
    assert len(reported) == 1, reported


_TWIN_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro, function_macro\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def add_await(cls):\n"
    "    cls.add_method_from_source(\n"
    "        'def __await__(self) -> int32:\\n    return 1')\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def add_limit(cls):\n"
    "    cls.add_method_from_source(\n"
    "        'def LIMIT(self) -> int32:\\n    return 1')\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def add_raise(ctx):\n"
    "    ctx.body[:] = ast.quote(\"raise ValueError('x')\")\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def add_return(ctx):\n"
    "    ctx.body.extend(ast.quote('return 5'))\n")

_TWIN_HEAD = (
    "from typing import ClassVar, Iterator\n"
    "from tpy import Own, int32\n"
    "from twinmac import add_await, add_limit, add_raise, add_return\n"
    "\n"
    "\n")


@pytest.mark.parametrize("macro, twin", [
    ("@add_await\n"
     "class A:\n"
     "    pass\n",
     "class A:\n"
     "    def __await__(self) -> int32:\n"
     "        return 1\n"),
    ("class A:\n"
     "    def __del__(self) -> None:\n"
     "        pass\n"
     "\n"
     "    @add_raise\n"
     "    def __move__(self, other: Own[A]) -> None:\n"
     "        pass\n",
     "class A:\n"
     "    def __del__(self) -> None:\n"
     "        pass\n"
     "\n"
     "    def __move__(self, other: Own[A]) -> None:\n"
     "        raise ValueError('x')\n"),
    ("@add_limit\n"
     "class A:\n"
     "    LIMIT: ClassVar[int32] = 3\n",
     "class A:\n"
     "    LIMIT: ClassVar[int32] = 3\n"
     "\n"
     "    def LIMIT(self) -> int32:\n"
     "        return 1\n"),
    ("@add_return\n"
     "def g() -> Iterator[int32]:\n"
     "    yield 1\n",
     "def g() -> Iterator[int32]:\n"
     "    yield 1\n"
     "    return 5\n"),
], ids=["class_macro_await", "macro_raise_in_move",
        "class_macro_method_vs_constant", "macro_return_in_generator"])
def test_macro_output_is_refused_as_its_twin(tmp_path, macro, twin):
    # Lines differ: macro output is located at its fragment line
    # (BUGS.md#macro-fragment-diag-local-line).
    errors = []
    for i, body in enumerate((macro, twin)):
        root = tmp_path / str(i)
        root.mkdir()
        (root / "twinmac.py").write_text(_TWIN_MAC)
        (root / "main.py").write_text(_TWIN_HEAD + body + "\nprint(1)\n")
        compiler = Compiler(root / "main.py", lib_dirs=list(_LIB_DIRS))
        with pytest.raises(SemanticError) as err:
            compiler.compile()
        assert err.value.loc is not None
        errors.append(str(err.value.message))
    assert errors[0] == errors[1]


def _context() -> SemanticContext:
    return SemanticContext(TypeRegistry(), Scope())


def test_rebound_globals_is_write_once():
    ctx = _context()
    with pytest.raises(AssertionError, match="read before"):
        ctx.rebound_globals
    ctx.publish_rebound_globals({"g": "f"})
    assert ctx.rebound_globals == {"g": "f"}
    with pytest.raises(AssertionError, match="decided twice"):
        ctx.publish_rebound_globals({})


def test_header_genexpr_is_write_once():
    ctx = _context()
    with pytest.raises(AssertionError, match="read before"):
        ctx.header_genexpr
    ctx.publish_header_genexpr(True)
    assert ctx.header_genexpr is True
    with pytest.raises(AssertionError, match="decided twice"):
        ctx.publish_header_genexpr(False)


# -- ratchets -----------------------------------------------------------------

def _sources() -> dict[str, ast.Module]:
    out = {}
    for path in sorted(_TPYC.rglob("*.py")):
        rel = path.relative_to(_TPYC).as_posix()
        if path.name.startswith("test_") or "__pycache__" in rel:
            continue
        out[rel] = ast.parse(path.read_text(), rel)
    return out


def _enclosing(tree: ast.Module) -> dict[ast.AST, str]:
    """Each node's enclosing function qualname ('' at module level)."""
    owner: dict[ast.AST, str] = {}

    def visit(node: ast.AST, prefix: str, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                name = f"{prefix}{child.name}"
                inner = name if not isinstance(child, ast.ClassDef) else func
                owner[child] = func
                visit(child, name + ".", inner)
            else:
                owner[child] = func
                visit(child, prefix, func)
    visit(tree, "", "")
    return owner


def _calls_of(name: str) -> set[tuple[str, str]]:
    """(file, enclosing function) of every call of `name`, as a plain or
    attribute call."""
    sites = set()
    for rel, tree in _sources().items():
        owner = _enclosing(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            called = (f.id if isinstance(f, ast.Name)
                      else f.attr if isinstance(f, ast.Attribute) else None)
            if called == name:
                sites.add((rel, owner[node]))
    return sites


def _defined(name: str) -> set[str]:
    return {rel for rel, tree in _sources().items()
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name}


def test_close_component_has_its_two_callers():
    assert _calls_of("close_component") == {
        ("compiler.py", "Compiler._close_component"),
        ("sema/analyzer.py", "SemanticAnalyzer.analyze")}
    assert _calls_of("_close_component") == {
        ("compiler.py", "Compiler._close_and_check")}


def test_declared_bounds_are_checked_at_one_site():
    assert _calls_of("check_declared_bounds") == {
        ("sema/analyzer.py", "SemanticAnalyzer.close_prerequisites")}


@pytest.mark.parametrize("scan", [
    "_check_no_return_value_in_generator", "check_cleanup_methods",
    "_warn_unmodeled_raise_causes", "global_write_facts",
    "module_has_header_genexpr", "_publish_member_order",
    "_publish_enter_self_borrow", "check_constant_heads_not_rebound",
])
def test_expanded_tree_scans_run_only_in_publish_body_facts(scan):
    recursion = ("sema/analyzer.py", scan)
    assert _calls_of(scan) - {recursion} == {
        ("sema/analyzer.py", "SemanticAnalyzer.publish_body_facts")}


def test_expansion_runs_only_in_expand_bodies():
    for name in ("_expand_function_macros_in", "_expand_builder_traces",
                 "_expand_builder_trace_top_level",
                 "desugar_suspension_positions"):
        sites = _calls_of(name)
        assert sites == {("sema/analyzer.py",
                          "SemanticAnalyzer.expand_bodies")}, name


# Reads of a module's `.functions` and of its records' `.methods` in
# sema/analyzer.py outside `module_defs`; a new walk over the module's
# definitions goes through `module_defs` instead of joining this list.
_DIRECT_DEF_WALKS = {
    ("module_def_sites", "functions"), ("module_def_sites", "methods"),
    ("SemanticAnalyzer._const_value_type_members", "methods"),
    ("SemanticAnalyzer._decide_const_withheld", "methods"),
    ("SemanticAnalyzer._discard_genexpr_function", "functions"),
    ("SemanticAnalyzer._finalize_generic_recursive_aliases", "functions"),
    ("SemanticAnalyzer._finalize_generic_recursive_aliases", "methods"),
    ("SemanticAnalyzer._fix_recursive_optional_annotations", "functions"),
    ("SemanticAnalyzer._fix_recursive_optional_annotations", "methods"),
    ("SemanticAnalyzer._register_module_shapes", "functions"),
    ("SemanticAnalyzer._resumable_function_infos", "functions"),
    ("SemanticAnalyzer._validate_record_method_linkage", "methods"),
    ("SemanticAnalyzer.analyze_body_passes", "functions"),
    ("SemanticAnalyzer.register_signatures", "functions"),
}


def _calls_all_records(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "all_records" for n in ast.walk(node))


def _direct_def_walks() -> set[tuple[str, str]]:
    """(enclosing function, attribute) of every read in sema/analyzer.py of
    a module's `.functions` or of the `.methods` of a record taken from
    `module.all_records()`; appending a function is no walk, and a walk of
    one record's methods is no walk over the module's definitions."""
    tree = _sources()["sema/analyzer.py"]
    owner = _enclosing(tree)
    parent = {child: node for node in ast.walk(tree)
              for child in ast.iter_child_nodes(node)}
    record_lists: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _calls_all_records(node.value):
            record_lists |= {(owner[node], t.id) for t in node.targets
                             if isinstance(t, ast.Name)}
    record_vars: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.comprehension)):
            continue
        func = owner[node.iter]
        if (isinstance(node.target, ast.Name)
                and (_calls_all_records(node.iter)
                     or any(isinstance(n, ast.Name)
                            and (func, n.id) in record_lists
                            for n in ast.walk(node.iter)))):
            record_vars.add((func, node.target.id))
    walks = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        value = node.value
        if node.attr == "functions":
            on_module = (isinstance(value, ast.Name) and value.id == "module"
                         or isinstance(value, ast.Attribute)
                         and value.attr in ("module", "_module"))
            use = parent[node]
            appended = isinstance(use, ast.Attribute) and use.attr == "append"
            if on_module and not appended:
                walks.add((owner[node], "functions"))
        elif (node.attr == "methods" and isinstance(value, ast.Name)
              and (owner[node], value.id) in record_vars):
            walks.add((owner[node], "methods"))
    return walks


def test_one_enumeration_of_module_defs():
    for gone in ("_module_defs", "_scanned_defs", "_nested_def_funcs",
                 "_block_defs", "_extract_exports",
                 "_resolve_cycle_member_defaults"):
        assert not _defined(gone), gone
    assert _defined("module_defs") == {"sema/analyzer.py"}
    assert _defined("module_def_sites") == {"sema/analyzer.py"}
    assert not (_TPYC / "parse" / "desugar_suspensions.py").exists()
    walks = _direct_def_walks()
    assert not walks - _DIRECT_DEF_WALKS, (
        "walk the module's definitions through `module_defs`: "
        f"{sorted(walks - _DIRECT_DEF_WALKS)}")
    assert not _DIRECT_DEF_WALKS - walks, (
        f"no longer walked directly; drop from the list: "
        f"{sorted(_DIRECT_DEF_WALKS - walks)}")


def test_one_helper_writes_the_first_built_field_sequence():
    writers = set()
    for rel, tree in _sources().items():
        owner = _enclosing(tree)
        for node in ast.walk(tree):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target] if isinstance(node, ast.AnnAssign)
                       else [])
            for t in targets:
                for sub in ast.walk(t):
                    if (isinstance(sub, ast.Attribute)
                            and sub.attr == "first_built_field_names"):
                        writers.add((rel, owner[node]))
    # The parser passes the pair to the TpyRecord it builds.
    assert writers == {("sema/registration.py",
                        "TypeRegistrar.infer_init_fields")}, writers
    assert {rel for rel, _ in _calls_of("order_fields_by_init")} == {
        "parse/parser.py", "sema/registration.py"}
    # Each writes the pair `order_fields_by_init` returns; the reorder
    # itself runs there and in the member-order decider only.
    assert _calls_of("reorder_fields_by_init") == {
        ("parse/parser.py", "order_fields_by_init"),
        ("sema/analyzer.py", "SemanticAnalyzer._publish_member_order")}


# `<record>.fields` reads in the backend: the declared view. The C++ member
# order is `RecordInfo.emitted_fields()`; a new read here is reviewed
# against it (the THIR validator enforces the constructor's order).
_FIELDS_READ_ALLOWLIST = Path(__file__).parent / "ratchet_record_fields_reads.txt"


def _backend_fields_reads() -> set[str]:
    out = set()
    for rel, tree in _sources().items():
        if not rel.startswith(("codegen_cpp/", "thir/", "interop/")):
            continue
        owner = _enclosing(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr == "fields"
                    and isinstance(node.ctx, ast.Load)):
                out.add(f"{rel}\t{owner[node]}")
    return out


def test_backend_record_fields_reads_are_reviewed():
    known = {line for line in _FIELDS_READ_ALLOWLIST.read_text().splitlines()
             if line and not line.startswith("#")}
    actual = _backend_fields_reads()
    new = sorted(actual - known)
    gone = sorted(known - actual)
    assert not new, ("`.fields` reads in the backend not on the reviewed "
                     "list (the C++ member order is "
                     "`RecordInfo.emitted_fields()`):\n  " + "\n  ".join(new))
    assert not gone, (f"{_FIELDS_READ_ALLOWLIST.name} lists reads that no "
                      "longer occur; delete them:\n  " + "\n  ".join(gone))


# `.written_body_yields` reads: the syntax answer to "does the body yield",
# for a reader that runs before the `expanded` seal, where a macro may still
# add or remove a `yield`. Every other reader asks `is_generator`, the
# expanded body's answer (raising before the seal).
_WRITTEN_YIELDS_ALLOWLIST = (Path(__file__).parent
                             / "ratchet_written_body_yields_reads.txt")


def test_written_body_yields_reads_are_reviewed():
    known = {line for line in _WRITTEN_YIELDS_ALLOWLIST.read_text().splitlines()
             if line and not line.startswith("#")}
    actual = set()
    for rel, tree in _sources().items():
        owner = _enclosing(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute)
                    and node.attr == "written_body_yields"
                    and isinstance(node.ctx, ast.Load)):
                actual.add(f"{rel}\t{owner[node]}")
    new = sorted(actual - known)
    gone = sorted(known - actual)
    assert not new, ("`.written_body_yields` reads not on the reviewed list "
                     "(after the `expanded` seal, read `is_generator`):\n  "
                     + "\n  ".join(new))
    assert not gone, (f"{_WRITTEN_YIELDS_ALLOWLIST.name} lists reads that no "
                      "longer occur; delete them:\n  " + "\n  ".join(gone))


def test_fresh_def_carries_no_fact():
    """A fresh def copy and every def nested in it carry none of the
    original's facts, and share no node with it; the original keeps its."""
    inner = TpyFunction(name="inner", params=[], return_type=None, body=[])
    func = TpyFunction(name="g", params=[], return_type=None,
                       body=[TpyNestedDef(func=inner)])
    publish_for_test(func, body_yields=False)
    publish_for_test(inner, body_yields=False)
    copy = fresh_def(func, name="h")
    copied_inner = copy.body[0].func
    assert copy.name == "h" and copied_inner is not inner
    assert copy.body is not func.body
    assert not is_published(copy, TpyFunction.body_yields)
    assert not is_published(copied_inner, TpyFunction.body_yields)
    with pytest.raises(FactNotFinal):
        copied_inner.is_generator
    assert func.is_generator is False and inner.is_generator is False


def test_fresh_def_without_changes():
    """With no changes the copy is the def as it stands, a new object."""
    func = TpyFunction(name="g", params=[], return_type=None, body=[],
                       is_method=True)
    publish_for_test(func, body_yields=False)
    copy = fresh_def(func)
    assert copy is not func and copy == func
    assert not is_published(copy, TpyFunction.body_yields)


def test_fresh_def_keeps_linked_defs_shared():
    """A def any def of the copy links to (`clone_of`, `overload_stub`) is a
    sibling: the copy links to it as itself, facts and all -- at the copy
    and at a def nested in it. A linked def the copy holds is copied."""
    sibling = TpyFunction(name="sibling", params=[], return_type=None, body=[])
    stub = TpyFunction(name="stub", params=[], return_type=None, body=[])
    publish_for_test(sibling, body_yields=True)
    publish_for_test(stub, body_yields=False)
    held = TpyFunction(name="held", params=[], return_type=None, body=[])
    inner = TpyFunction(name="inner", params=[], return_type=None, body=[],
                        clone_of=sibling, overload_stub=stub)
    other = TpyFunction(name="other", params=[], return_type=None, body=[],
                        clone_of=held)
    func = TpyFunction(name="g", params=[], return_type=None,
                       body=[TpyNestedDef(func=inner), TpyNestedDef(func=held),
                             TpyNestedDef(func=other)],
                       clone_of=sibling, overload_stub=stub)
    copy = fresh_def(func)
    c_inner, c_held, c_other = (s.func for s in copy.body)
    assert copy.clone_of is sibling and copy.overload_stub is stub
    assert c_inner.clone_of is sibling and c_inner.overload_stub is stub
    assert sibling.is_generator is True and stub.is_generator is False
    assert c_held is not held and c_other.clone_of is c_held



def test_fresh_def_shares_registry_records():
    """A call's resolved callee is a registry record the copy refers to, not
    part of it: the copy keeps the callee by identity and does not reach its
    body (a copy that did would copy the whole call chain below it)."""
    callee_body = [TpyReturn(value=None)]
    callee = FunctionInfo(name="callee", params=[], return_type=None)
    callee.body = callee_body
    call = TpyCall(func=TpyName(name="callee"), args=[])
    call.resolved_function_info = callee
    func = TpyFunction(name="g", params=[], return_type=None,
                       body=[TpyExprStmt(expr=call)])
    copied_call = fresh_def(func).body[0].expr
    assert copied_call is not call
    assert copied_call.resolved_function_info is callee
    assert callee.body is callee_body

_ORIGIN_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro\n"
    "\n"
    "_SHARED = ast.quote_fun('def __init__(self) -> None:\\n    pass')\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def first(cls):\n"
    "    cls.add_method(_SHARED)\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def second(cls):\n"
    "    cls.add_method(_SHARED)\n")

_ORIGIN_MAIN = (
    "from tpy import int32\n"
    "from originmac import first, second\n"
    "\n"
    "\n"
    "@first\n"
    "class A:\n"
    "    pass\n"
    "\n"
    "\n"
    "class Base:\n"
    "    def __init__(self, v: int32) -> None:\n"
    "        self.v = v\n"
    "\n"
    "\n"
    "@second\n"
    "class B(Base):\n"
    "    pass\n"
    "\n"
    "\n"
    "print(B().v)\n")


def test_each_installation_is_stamped_by_its_own_macro(tmp_path):
    """One def two macros install: each class's copy names the macro that
    installed it, and the macro's def is left as the macro built it."""
    compiler = _compile(tmp_path, {"originmac.py": _ORIGIN_MAC,
                                   "main.py": _ORIGIN_MAIN})
    warnings = _reported(compiler, "does not call 'Base.__init__'")
    assert len(warnings) == 1 and "'@second'" in warnings[0], warnings


_COPY_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, call_macro, function_macro, types\n"
    "\n"
    "saved = []\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def capture(ctx):\n"
    "    saved.append(ctx.body[0])\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def twice(ctx):\n"
    "    node = saved[0]\n"
    "    branch = ast.quote('if False:\\n    pass')[0]\n"
    "    branch.then_body[:] = [node]\n"
    "    ctx.body[:] = [branch, node, *ast.quote('return inner()')]\n"
    "\n"
    "\n"
    "@call_macro\n"
    "def use(ctx):\n"
    "    node = saved[0]\n"
    "    handle = ast.fresh_tmp('inner')\n"
    "    old = node.func.name\n"
    "    node.func.name = handle\n"
    "    try:\n"
    "        f = ctx.emit_function('wrapped', [], types.int32,\n"
    "                              [node, ast.return_(ast.call(handle))])\n"
    "    finally:\n"
    "        node.func.name = old\n"
    "    return ast.call(f)\n")

_COPY_DEP = (
    "from tpy import int32\n"
    "from copymac import capture\n"
    "\n"
    "\n"
    "@capture\n"
    "def base() -> int32:\n"
    "    def inner() -> int32:\n"
    "        return 2\n"
    "    return inner()\n")

_COPY_MAIN = (
    "from tpy import int32\n"
    "from copydep import base\n"
    "from copymac import twice, use\n"
    "\n"
    "\n"
    "@twice\n"
    "def later() -> int32:\n"
    "    return 0\n"
    "\n"
    "\n"
    "def hit() -> int32:\n"
    "    return use()\n"
    "\n"
    "\n"
    "print(base(), later(), hit())\n")


def test_a_def_another_module_analyzed_is_copied_fresh(tmp_path):
    """A def a macro takes from another module's analyzed body and places
    again -- a second time in a function macro's output (`unshare`), in a
    call macro's helper (the installer) -- is a copy its module decides."""
    compiler = _compile(tmp_path, {"copymac.py": _COPY_MAC,
                                   "copydep.py": _COPY_DEP,
                                   "main.py": _COPY_MAIN})
    names = [name for module, name in compiler.def_names.values()
             if module == "__main__"]
    assert "later.inner" in names, names
    assert any(n.startswith("__tpy_m_wrapped.") for n in names), names


_LINKED_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, call_macro, class_macro,\n"
    "                            types)\n"
    "\n"
    "\n"
    "def _pair():\n"
    "    stub = ast.quote_fun('def declaration(self) -> int32:\\n    return 17')\n"
    "    method = ast.quote_fun('def get(self) -> int32:\\n    return 17')\n"
    "    method.overload_stub = stub\n"
    "    return method, stub\n"
    "\n"
    "\n"
    "def _nested_linked():\n"
    "    body = ast.quote('def inner() -> int32:\\n    return 17\\nreturn inner()')\n"
    "    body[0].func.clone_of = ast.quote_fun('def other() -> int32:\\n    return 1')\n"
    "    return body\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def add_pair(cls):\n"
    "    method, stub = _pair()\n"
    "    cls.add_method(stub)\n"
    "    cls.add_method(method)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class MakeRecord:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        ctx.emit_record('Emitted', [], list(_pair()))\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class MakeFunction:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        name = ctx.emit_function('made', [], types.int32, _nested_linked())\n"
    "        ctx.replace_call(name, args)\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n"
    "\n"
    "\n"
    "@call_macro\n"
    "def use(ctx):\n"
    "    return ast.call(ctx.emit_function('helper', [], types.int32,\n"
    "                                      _nested_linked()))\n")

_LINKED_MAINS = {
    "add_method": ("from tpy import int32\n"
                   "from linkedmac import add_pair\n"
                   "\n"
                   "\n"
                   "@add_pair\n"
                   "class Added:\n"
                   "    def __init__(self) -> None:\n"
                   "        pass\n"),
    "emit_record": ("from tpy import int32\n"
                    "from linkedmac import MakeRecord\n"
                    "\n"
                    "\n"
                    "def work() -> int32:\n"
                    "    m = MakeRecord()\n"
                    "    n = m.build()\n"
                    "    return n\n"),
    "emit_function": ("from tpy import int32\n"
                      "from linkedmac import MakeFunction\n"
                      "\n"
                      "\n"
                      "def work() -> int32:\n"
                      "    m = MakeFunction()\n"
                      "    n = m.build()\n"
                      "    return n\n"),
    "call_macro_helper": ("from tpy import int32\n"
                          "from linkedmac import use\n"
                          "\n"
                          "\n"
                          "def work() -> int32:\n"
                          "    return use()\n"),
}

def _refused(macro: str, what: str, link: str) -> str:
    """The hand-over refusal of `macro` for def `what` (quoted, or "a
    generated function") carrying an `overload` or `readonly` link."""
    article, decorator = (("an", "@overload") if link == "overload"
                          else ("a", "@auto_readonly"))
    return (f"macro '{macro}' sets {article} {link} link on {what}; write "
            f"{decorator} on the def in the quoted source instead")


# Where each `_LINKED_MAINS` refusal points (the class, or the builder's or
# call macro's call), and its text.
_LINKED_AT = {
    "add_method": (6, _refused("add_pair", "'get'", "overload")),
    "emit_record": (7, _refused("linkedmac.MakeRecord.build", "'get'",
                                "overload")),
    "emit_function": (7, _refused("linkedmac.MakeFunction.build", "'inner'",
                                  "readonly")),
    "call_macro_helper": (6, _refused("use", "'inner'", "readonly")),
}


@pytest.mark.parametrize("site", sorted(_LINKED_MAINS))
def test_handed_over_def_carrying_a_link_is_refused(tmp_path, site):
    """A def a macro hands over -- a method, or a def nested in an emitted
    body -- carrying an overload or `@auto_readonly` link it set by hand is
    refused where it is handed over, naming the macro: the links come only
    from declarations."""
    for name, text in {"linkedmac.py": _LINKED_MAC,
                       "main.py": _LINKED_MAINS[site]}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    line, message = _LINKED_AT[site]
    assert str(err.value) == message, str(err.value)
    assert err.value.loc.line == line


# Further hand-over shapes, each refused before anything follows the link:
# (macro module, main, the error, its line).
_HANDOVER_SHAPES = {
    # The refusal of the second of two class macros names it, at the class.
    "class_line": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, class_macro\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def first(cls):\n"
        "    pass\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def second(cls):\n"
        "    f = ast.quote_fun('def get(self) -> int32: return 17')\n"
        "    f.clone_of = ast.quote_fun('def other(self) -> int32: return 2')\n"
        "    cls.add_method(f)\n",
        "from tpy import int32\n"
        "from hmac_ import first, second\n"
        "\n"
        "@second\n"
        "@first\n"
        "class Destination:\n"
        "    pass\n",
        _refused("second", "'get'", "readonly"), 6),
    # A generator expression's frame def in a call macro's helper, whose
    # link `unshare` would otherwise follow into the macro's stub.
    "helper_genexpr_frame": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, call_macro, types\n"
        "\n"
        "\n"
        "@call_macro\n"
        "def use(ctx):\n"
        "    f = ast.fresh_tmp('i')\n"
        "    ge = ast.quote_expr('(I for I in [1])', names={'I': f})\n"
        "    m = ast.quote_fun('def sample() -> int32: return 5')\n"
        "    m.overload_stub = ast.quote_fun('def declaration() -> int32: return 2')\n"
        "    ge.frame_func = m\n"
        "    dest = ast.fresh_tmp('unused')\n"
        "    stmt = ast.quote('DEST = VAL', names={'DEST': dest, 'VAL': ast.int_lit(2)})[0]\n"
        "    stmt.init = ge\n"
        "    h = ctx.emit_function('wrap', [], types.int32,\n"
        "                          [stmt, ast.return_(ast.int_lit(20))])\n"
        "    return ast.call(h)\n",
        "from tpy import int32\n"
        "from hmac_ import use\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    return use()\n",
        _refused("use", "'sample'", "overload"), 6),
    # A helper def linking to itself is refused before the helper's
    # structure key would follow the link around.
    "helper_self_link": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, call_macro, types\n"
        "\n"
        "\n"
        "@call_macro\n"
        "def use(ctx):\n"
        "    f = ast.fresh_tmp('inner')\n"
        "    stmt = ast.quote('def INNER() -> int32:\\n    return 3', names={'INNER': f})[0]\n"
        "    stmt.func.overload_stub = stmt.func\n"
        "    h = ctx.emit_function('wrap', [], types.int32,\n"
        "                          [stmt, ast.return_(ast.call(f))])\n"
        "    return ast.call(h)\n",
        "from tpy import int32\n"
        "from hmac_ import use\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    return use()\n",
        _refused("use", "a generated function", "overload"), 6),
    # The body a function macro leaves.
    "function_macro_body": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, function_macro\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def install(ctx):\n"
        "    body = ast.quote('def inner() -> int32:\\n    return 17\\nreturn inner()')\n"
        "    body[0].func.overload_stub = ast.quote_fun('def declaration() -> int32: return 1')\n"
        "    ctx.body[:] = body\n",
        "from tpy import int32\n"
        "from hmac_ import install\n"
        "\n"
        "\n"
        "@install\n"
        "def get() -> int32:\n"
        "    return 2\n",
        _refused("install", "'inner'", "overload"), 6),
    # Builder output given as an iterator is read once, then checked.
    "builder_iterators": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import TypeInfo, ast, builder_macro, builder_terminal, types\n"
        "\n"
        "\n"
        "@builder_macro\n"
        "class Make:\n"
        "    def __init__(self, ctx, args):\n"
        "        pass\n"
        "\n"
        "    @builder_terminal\n"
        "    def build(self, ctx, args):\n"
        "        body = ast.quote('def inner() -> int32:\\n    return 17\\nreturn inner()')\n"
        "        body[0].func.clone_of = ast.quote_fun('def other() -> int32: return 1')\n"
        "        name = ctx.emit_function('made', [], types.int32, iter(body))\n"
        "        ctx.replace_call(name, args)\n"
        "        return TypeInfo.from_tpy_type(types.int32)\n",
        "from tpy import int32\n"
        "from hmac_ import Make\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    m = Make()\n"
        "    n = m.build()\n"
        "    return n\n",
        _refused("hmac_.Make.build", "'inner'", "readonly"), 7),
    # The same refusal from a deferred class callback names the same macro
    # at the same line as the eager one (`class_line`).
    "class_deferred_same_line": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, class_macro\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def first(cls):\n"
        "    pass\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def second(cls):\n"
        "    f = ast.quote_fun('def get(self) -> int32: return 17')\n"
        "    f.clone_of = ast.quote_fun('def other(self) -> int32: return 2')\n"
        "    cls.defer_until_macros_complete(lambda dest: dest.add_method(f))\n",
        "from tpy import int32\n"
        "from hmac_ import first, second\n"
        "\n"
        "@second\n"
        "@first\n"
        "class Destination:\n"
        "    pass\n",
        _refused("second", "'get'", "readonly"), 6),
    # A function macro on an overload implementation: the refusal names it
    # at the line the implementation's overload copy takes from its stub.
    "function_macro_on_overload": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, function_macro\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def install(ctx):\n"
        "    s = ast.quote('def inside() -> int32: return 17')[0]\n"
        "    s.func.clone_of = s.func\n"
        "    ctx.body.insert(0, s)\n",
        "from typing import overload\n"
        "from tpy import int32\n"
        "from hmac_ import install\n"
        "\n"
        "class A:\n"
        "    @overload\n"
        "    def get(self, x: int32) -> int32: ...\n"
        "\n"
        "    @install\n"
        "    def get(self, x: int32) -> int32:\n"
        "        return x\n",
        _refused("install", "'inside'", "readonly"), 7),
    # A def named by a handle token is a generated function.
    "function_macro_token_name": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, function_macro\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def install(ctx):\n"
        "    f = ast.fresh_tmp('inner')\n"
        "    ctx.body[:] = ast.quote('def F() -> int32: return 7\\nreturn F()', names={'F': f})\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def inspect(ctx):\n"
        "    d = ctx.body[0].func\n"
        "    d.overload_stub = d\n",
        "from hmac_ import install, inspect\n"
        "from tpy import int32\n"
        "@inspect\n"
        "@install\n"
        "def get() -> int32:\n"
        "    return 2\n",
        _refused("inspect", "a generated function", "overload"), 5),
    # A builder's spelled temporary is a generated function too, and a
    # record given as an iterator is read once, then checked.
    "builder_record_iterator_spelled_name": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import TypeInfo, ast, builder_macro, builder_terminal, types\n"
        "\n"
        "\n"
        "@builder_macro\n"
        "class Make:\n"
        "    def __init__(self, ctx, args):\n"
        "        pass\n"
        "\n"
        "    @builder_terminal\n"
        "    def build(self, ctx, args):\n"
        "        m = ast.quote_fun('def get(self) -> int32: return 17')\n"
        "        m.name = ast.fresh_tmp('get')\n"
        "        m.overload_stub = ast.quote_fun('def other(self) -> int32: return 2')\n"
        "        ctx.emit_record('R', [], iter([m]))\n"
        "        return TypeInfo.from_tpy_type(types.int32)\n",
        "from tpy import int32\n"
        "from hmac_ import Make\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    m = Make()\n"
        "    n = m.build()\n"
        "    return n\n",
        _refused("hmac_.Make.build", "a generated function", "overload"), 7),
    # A context the builder kept from its constructor is closed: the error
    # is at the handler that uses it (`build`), not at the constructor, and
    # comes before the def's link is read.
    "builder_kept_context": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import TypeInfo, ast, builder_macro, builder_terminal, types\n"
        "\n"
        "\n"
        "@builder_macro\n"
        "class Make:\n"
        "    def __init__(self, ctx, args):\n"
        "        self.original = ctx\n"
        "\n"
        "    @builder_terminal\n"
        "    def build(self, ctx, args):\n"
        "        m = ast.quote_fun('def get(self) -> int32: return 17')\n"
        "        m.overload_stub = ast.quote_fun('def other(self) -> int32: return 2')\n"
        "        self.original.emit_record('R', [], [m])\n"
        "        return TypeInfo.from_tpy_type(types.int32)\n",
        "from tpy import int32\n"
        "from hmac_ import Make\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    m = Make()\n"
        "    n = m.build()\n"
        "    return n\n",
        "macro 'hmac_.Make.build' uses the builder context of 'hmac_.Make' "
        "after its callback returned; use the context passed to this callback",
        7),
    # A call macro's own result -- not an emitted helper -- holding a
    # generator expression whose frame def carries a link.
    "call_macro_result_frame": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, call_macro\n"
        "\n"
        "\n"
        "@call_macro\n"
        "def use(ctx):\n"
        "    f = ast.fresh_tmp('i')\n"
        "    ge = ast.quote_expr('(I for I in [1])', names={'I': f})\n"
        "    m = ast.quote_fun('def sample() -> int32: return 5')\n"
        "    m.overload_stub = ast.quote_fun('def declaration() -> int32: return 2')\n"
        "    ge.frame_func = m\n"
        "    return ge\n",
        "from tpy import int32\n"
        "from hmac_ import use\n"
        "\n"
        "\n"
        "def work() -> int32:\n"
        "    return sum(use())\n",
        _refused("use", "'sample'", "overload"), 6),
    # A function macro on a method a class macro built with `ast.function`
    # (no line of its own) is refused at the class.
    "function_macro_on_synthesized_method": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, class_macro, function_macro, types\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def make(cls):\n"
        "    m = ast.function('read', [], types.int32,\n"
        "                     [ast.return_(ast.int_lit(17))], is_method=True)\n"
        "    m.pending_macros.append(('hmac_.inspect', {}))\n"
        "    cls.add_method(m)\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def inspect(ctx):\n"
        "    stmt = ast.quote('def inner() -> int32: return 7')[0]\n"
        "    stmt.func.clone_of = stmt.func\n"
        "    ctx.body.insert(0, stmt)\n",
        "from tpy import int32\n"
        "from hmac_ import make, inspect\n"
        "\n"
        "@make\n"
        "class R:\n"
        "    pass\n",
        _refused("inspect", "'inner'", "readonly"), 5),
}

_GENERATED_DEP = (
    "from tpy import int32\n"
    "from hmac_ import capture\n"
    "\n"
    "\n"
    "@capture\n"
    "def make() -> int32:\n"
    "    return sum(i for i in range(3))\n")


@pytest.mark.parametrize("shape", sorted(_HANDOVER_SHAPES))
def test_handover_shapes_are_refused_at_the_macro(tmp_path, shape):
    mac, main, message, line = _HANDOVER_SHAPES[shape]
    for name, text in {"hmac_.py": mac, "main.py": main}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == message, str(err.value)
    assert err.value.loc.line == line


def test_kept_generator_expression_has_no_frame_def(tmp_path, capsys):
    """A generator expression a macro kept from a module analyzed since is
    the macro's own: it holds no frame def the analysis made, so no def
    with a compiler-made name is there to hand over."""
    mac = ("__tpy__ = {'mod': 'macro'}\n"
           "from tpyc.macro_api import class_macro, function_macro\n"
           "saved = []\n"
           "\n"
           "\n"
           "@function_macro\n"
           "def capture(ctx):\n"
           "    saved.append(ctx.body[0].value.args[0])\n"
           "\n"
           "\n"
           "@class_macro\n"
           "def look(cls):\n"
           "    print('kept:', type(saved[0]).__name__, saved[0].frame_func)\n")
    main = ("from dep import make\n"
            "from hmac_ import look\n"
            "\n"
            "\n"
            "@look\n"
            "class R:\n"
            "    pass\n")
    compiler = _compile(tmp_path, {"hmac_.py": mac, "dep.py": _GENERATED_DEP,
                                   "main.py": main})
    assert "kept: TpyGeneratorExpression None" in capsys.readouterr().out
    # The program's own node was analyzed.
    make = next(f for f in compiler.modules["dep"].ast.functions
                if f.name == "make")
    assert make.body[0].value.args[0].frame_func is not None


_EXPANDED_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import class_macro, function_macro\n"
    "saved = []\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def capture(ctx):\n"
    "    saved.append(ctx.body[0].value)\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def look(cls):\n"
    "    for call in saved:\n"
    "        print('kept:', call.method, call.resolved_function_info)\n")

_EXPANDED_DEP = (
    "from typing import overload\n"
    "from tpy import int32, auto_readonly\n"
    "from expmac import capture\n"
    "\n"
    "\n"
    "class Donor:\n"
    "    @overload\n"
    "    def read(self, n: int32) -> int32: ...\n"
    "    def read(self, n: int32) -> int32:\n"
    "        return n\n"
    "\n"
    "    @auto_readonly\n"
    "    def inspect(self) -> int32:\n"
    "        return 12\n"
    "\n"
    "\n"
    "@capture\n"
    "def call_read(obj: Donor) -> int32:\n"
    "    return obj.read(7)\n"
    "\n"
    "\n"
    "@capture\n"
    "def call_inspect(obj: Donor) -> int32:\n"
    "    return obj.inspect()\n")


@pytest.mark.parametrize("index,method", [(0, "read"), (1, "inspect")])
def test_kept_call_names_no_expanded_method(tmp_path, capsys, index, method):
    """A call a macro kept from a module analyzed since names no callee: a
    method its class's expansion linked -- an overload copy, an
    `@auto_readonly` twin -- is out of a later macro's reach."""
    main = ("from dep import Donor, call_read, call_inspect\n"
            "from expmac import look\n"
            "\n"
            "\n"
            "@look\n"
            "class Destination:\n"
            "    pass\n")
    compiler = _compile(tmp_path, {"expmac.py": _EXPANDED_MAC,
                                   "dep.py": _EXPANDED_DEP, "main.py": main})
    assert f"kept: {method} None\n" in capsys.readouterr().out
    # The program's own call names the linked method.
    caller = compiler.modules["dep"].ast.functions[index]
    body = caller.body[0].value.resolved_function_info.body
    assert body.overload_stub is not None or body.clone_of is not None


_TWICE_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, class_macro, types)\n"
    "\n"
    "M = ast.quote_fun('def m(self) -> int32:\\n    return 17')\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def twice(cls):\n"
    "    cls.add_method(M)\n"
    "    cls.add_method(M)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        ctx.emit_record('Emitted', [], [M, M])\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_TWICE_MAINS = {
    "add_method": ("from twicemac import twice\n"
                   "\n"
                   "\n"
                   "@twice\n"
                   "class Added:\n"
                   "    def __init__(self) -> None:\n"
                   "        pass\n"),
    "emit_record": ("from tpy import int32\n"
                    "from twicemac import Make\n"
                    "\n"
                    "\n"
                    "def work() -> int32:\n"
                    "    b = Make()\n"
                    "    n = b.build()\n"
                    "    return n\n"),
}


@pytest.mark.parametrize("site", sorted(_TWICE_MAINS))
def test_same_def_handed_over_twice_installs_two_defs(tmp_path, site):
    """`[m, m]`: two installations, two distinct defs (then refused as a
    redefinition, as two written `def m` are)."""
    for name, text in {"twicemac.py": _TWICE_MAC,
                       "main.py": _TWICE_MAINS[site]}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError, match="'m' defined twice"):
        compiler.compile()
    record = next(iter(compiler.modules["main"].ast.all_records()))
    first, second = [m for m in record.methods if m.name == "m"]
    assert first is not second


_SHARED_INNER_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, types)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        left = ast.quote_fun('def left(self, x: int32) -> bool:\\n'\n"
    "                             '    def inner() -> bool:\\n'\n"
    "                             '        return isinstance(x, int32)\\n'\n"
    "                             '    return inner()')\n"
    "        right = ast.quote_fun('def right(self, x: str) -> bool:\\n'\n"
    "                              '    def inner() -> bool:\\n'\n"
    "                              '        return isinstance(x, int32)\\n'\n"
    "                              '    return inner()')\n"
    "        right.body[0].func = left.body[0].func\n"
    "        rec = ctx.fresh_module_name('Rec')\n"
    "        ctx.emit_record(rec, [], [left, right])\n"
    "        name = ctx.fresh_module_name('work')\n"
    "        body = ast.quote(f'r = {rec}()\\nprint(r.left(7), r.right(\"s\"))\\nreturn 17')\n"
    "        ctx.emit_function(name, [], types.int32, body)\n"
    "        ctx.replace_call(name, args)\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")


def test_methods_sharing_a_nested_def_each_install_their_own(tmp_path):
    """Two methods handed over together holding one nested def each get a
    copy of it, analyzed apart: `right`'s `x` is a `str`."""
    main = ("from tpy import int32\n"
            "from sharedmac import Make\n"
            "\n"
            "\n"
            "def work() -> int32:\n"
            "    m = Make()\n"
            "    n = m.build()\n"
            "    return n\n"
            "\n"
            "\n"
            "print(work())\n")
    compiler = _compile(tmp_path, {"sharedmac.py": _SHARED_INNER_MAC,
                                   "main.py": main})
    record = next(r for r in compiler.modules["main"].ast.all_records()
                  if "Rec" in r.name)
    methods = {m.name: m for m in record.methods}
    assert methods["left"].body[0].func is not methods["right"].body[0].func
    header, _source = compiler.generate_code_to_strings(compiler.modules["main"])
    left = header[header.index("::left(int32_t x)"):]
    right = header[header.index("::right(std::string_view x)"):]
    assert left[:left.index("return inner()")].count("return true;") == 1
    assert right[:right.index("return inner()")].count("return false;") == 1


_CATCH_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (MacroError, TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, class_macro, types)\n"
    "\n"
    "\n"
    "def _linked():\n"
    "    m = ast.quote_fun('def read(self) -> int32: return 3')\n"
    "    m.overload_stub = m\n"
    "    return m\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def make(cls):\n"
    "    try:\n"
    "        cls.add_method(_linked())\n"
    "    except MacroError:\n"
    "        cls.add_method(ast.quote_fun('def read(self) -> int32: return 17'))\n"
    "\n"
    "\n"
    "def _later(cls):\n"
    "    try:\n"
    "        cls.add_method(_linked())\n"
    "    except MacroError:\n"
    "        cls.add_method(ast.quote_fun('def read(self) -> int32: return 19'))\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def make_later(cls):\n"
    "    cls.defer_until_macros_complete(_later)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        try:\n"
    "            ctx.emit_record('Bad', [], [_linked()])\n"
    "        except MacroError:\n"
    "            pass\n"
    "        inner = ast.quote('def inner() -> int32: return 7')[0]\n"
    "        inner.func.clone_of = inner.func\n"
    "        try:\n"
    "            ctx.emit_function('bad', [], types.int32, [inner])\n"
    "        except MacroError as err:\n"
    "            print('builder caught at', err.loc.line)\n"
    "        name = ctx.emit_function('made', [], types.int32,\n"
    "                                 [ast.return_(ast.int_lit(17))])\n"
    "        ctx.replace_call(name, args)\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_CATCH_MAIN = (
    "from tpy import int32\n"
    "from catchmac import Make, make, make_later\n"
    "\n"
    "\n"
    "@make\n"
    "class R:\n"
    "    pass\n"
    "\n"
    "\n"
    "@make_later\n"
    "class L:\n"
    "    pass\n"
    "\n"
    "\n"
    "def work() -> int32:\n"
    "    m = Make()\n"
    "    n = m.build()\n"
    "    return n\n"
    "\n"
    "\n"
    "print(R().read(), L().read(), work())\n")


def _literal(expr: object) -> object:
    """The literal under an analyzed expression's coercions."""
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    return expr.value


def test_macro_catches_the_refusal_and_recovers(tmp_path, capsys):
    """The refusal is a macro error while the macro runs: a class macro, a
    deferred class callback and a builder (`emit_record`, `emit_function`)
    catch it and go on with other output -- the recovered method is
    installed, the refused one is not."""
    compiler = _compile(tmp_path, {"catchmac.py": _CATCH_MAC,
                                   "main.py": _CATCH_MAIN})
    records = {r.name.rsplit(".", 1)[-1]: r
               for r in compiler.modules["main"].ast.all_records()}
    for name, value in (("R", 17), ("L", 19)):
        reads = [m for m in records[name].methods if m.name == "read"]
        assert len(reads) == 1, name
        assert reads[0].overload_stub is None
        assert _literal(reads[0].body[0].value) == value, name
    assert not any("Bad" in n for n in records)
    assert "builder caught at 17" in capsys.readouterr().out.splitlines()


_CALL_CATCH_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import MacroError, ast, call_macro, types\n"
    "\n"
    "\n"
    "@call_macro\n"
    "def repair(ctx):\n"
    "    stmt = ast.quote('def inner() -> int32: return 7')[0]\n"
    "    stmt.func.clone_of = stmt.func\n"
    "    try:\n"
    "        ctx.emit_function('helper', [], types.int32,\n"
    "                          [stmt, ast.return_(ast.int_lit(1))])\n"
    "    except MacroError as err:\n"
    "        print('call macro caught at', err.loc.line)\n"
    "        return ast.int_lit(17)\n"
    "    return ast.int_lit(1)\n")

_CALL_CATCH_MAIN = (
    "from tpy import int32\n"
    "from ccmac import repair\n"
    "\n"
    "\n"
    "def get() -> int32:\n"
    "    return repair()\n")


def test_call_macro_catches_the_helper_refusal(tmp_path, capsys):
    """A call macro's `emit_function` refusal is a macro error at the call:
    the macro catches it and returns other output."""
    compiler = _compile(tmp_path, {"ccmac.py": _CALL_CATCH_MAC,
                                   "main.py": _CALL_CATCH_MAIN})
    get = next(f for f in compiler.modules["main"].ast.functions
               if f.name == "get")
    assert _literal(get.body[0].value) == 17
    assert "call macro caught at 6" in capsys.readouterr().out.splitlines()


_SAVED_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import MacroError, ast, class_macro\n"
    "errors = []\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def remember(cls):\n"
    "    m = ast.quote_fun('def read(self) -> int32: return 17')\n"
    "    m.overload_stub = m\n"
    "    try:\n"
    "        cls.add_method(m)\n"
    "    except MacroError as err:\n"
    "        errors.append(err)\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def report(cls):\n"
    "    print('raised again from', cls.name)\n"
    "    raise errors[0]\n")

_SAVED_MAIN = (
    "from savedmac import remember, report\n"
    "\n"
    "@remember\n"
    "class A:\n"
    "    pass\n"
    "\n"
    "@report\n"
    "class B:\n"
    "    pass\n")


def test_saved_refusal_keeps_its_own_line(tmp_path, capsys):
    """A refusal a macro saves on class `A` and raises again from class
    `B`'s macro reports where it was refused: `A`'s line."""
    for name, text in {"savedmac.py": _SAVED_MAC, "main.py": _SAVED_MAIN}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == _refused("remember", "'read'", "overload"), str(err.value)
    assert err.value.loc.line == 4
    # The error came through `B`'s macro, not straight from `A`'s.
    assert "raised again from B" in capsys.readouterr().out.splitlines()


_SYNTH_ERROR_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import MacroError, ast, class_macro, function_macro, types\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def make(cls):\n"
    "    m = ast.function('read', [], types.int32,\n"
    "                     [ast.return_(ast.int_lit(17))], is_method=True)\n"
    "    m.pending_macros.append(('synthmac.WHICH', {}))\n"
    "    cls.add_method(m)\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def fail(ctx):\n"
    "    raise MacroError('fail: no')\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def fail_ctx(ctx):\n"
    "    ctx.warning('w')\n"
    "    ctx.error('no')\n")


@pytest.mark.parametrize("which,message", [("fail", "fail: no"),
                                           ("fail_ctx", "no")])
def test_function_macro_error_on_a_synthesized_method_at_its_class(
        tmp_path, which, message):
    """Any error of a function macro on a method a class macro built with
    `ast.function` (which has no line) points at the class, as the
    hand-over refusal there does: a raised `MacroError`, and the context's
    own `error` and `warning`."""
    main = ("from synthmac import make\n"
            "\n"
            "\n"
            "@make\n"
            "class R:\n"
            "    pass\n")
    mac = _SYNTH_ERROR_MAC.replace("WHICH", which)
    for name, text in {"synthmac.py": mac, "main.py": main}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == message
    assert err.value.loc.line == 5
    if which == "fail_ctx":
        warnings = _reported(compiler, "warning: w")
        assert len(warnings) == 1 and warnings[0].startswith("main.py:5:"), warnings


_GEN_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro, function_macro, types\n"
    "_count = 0\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def nest(ctx):\n"
    "    block = ast.quote('if False:\\n    def inner() -> int32: return 0')[0]\n"
    "    block.then_body[0].func = ast.quote_fun(\n"
    "        'def inner() -> Iterator[int32]: yield 7')\n"
    "    ctx.body.insert(0, block)\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def yield_first(ctx):\n"
    "    global _count\n"
    "    _count += 1\n"
    "    if _count == 1:\n"
    "        ctx.body[:] = ast.quote('yield 1')\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def bad_init(cls):\n"
    "    cls.add_method(ast.function('__init__', [], types.void,\n"
    "                                ast.quote('yield 1'), is_method=True))\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def nest_built(ctx):\n"
    "    block = ast.quote('if False:\\n    def inner() -> int32: return 0')[0]\n"
    "    block.then_body[0].func = ast.function('inner', [], types.int32,\n"
    "                                           ast.quote('yield 7'))\n"
    "    ctx.body.insert(0, block)\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def returns_in_generator(cls):\n"
    "    sig = ast.quote_fun('def items(self) -> Iterator[int32]: pass')\n"
    "    cls.add_method(ast.function('items', [], sig.return_type,\n"
    "                                ast.quote('yield 1\\nreturn 2'),\n"
    "                                is_method=True))\n")

_NESTED_GENERATOR = ("nested generator functions are not supported (function "
                     "'{}' contains 'yield'); define the generator at module "
                     "or class level")

_GEN_MAINS = {
    # A nested def a function macro writes as a generator gets the written
    # twin's refusal (`nested generator functions are not supported`). Its
    # line is the quote's own, read against the file
    # (BUGS.md#macro-fragment-diag-local-line), so it is not pinned.
    "nested_generator": (
        "from tpy import int32\n"
        "from genmac_ import nest\n"
        "\n"
        "\n"
        "@nest\n"
        "def work() -> int32:\n"
        "    return 17\n",
        _NESTED_GENERATOR.format("inner"), None),
    # A def in a module-level block is nested, as it is written.
    "module_block_true": (
        "from typing import Iterator\n"
        "from tpy import int32\n"
        "\n"
        "if True:\n"
        "    def g() -> Iterator[int32]:\n"
        "        yield 1\n",
        _NESTED_GENERATOR.format("g"), 5),
    "module_block_false": (
        "from typing import Iterator\n"
        "from tpy import int32\n"
        "\n"
        "if False:\n"
        "    def g() -> Iterator[int32]:\n"
        "        yield 1\n",
        _NESTED_GENERATOR.format("g"), 5),
    "module_block_int_return": (
        "from tpy import int32\n"
        "\n"
        "if True:\n"
        "    def g() -> int32:\n"
        "        yield 1\n",
        _NESTED_GENERATOR.format("g"), 4),
    # A line-less `ast.function` nested in a method is refused at the
    # method, its nearest enclosing def with a line.
    "nested_built_in_method": (
        "from tpy import int32\n"
        "from genmac_ import nest_built\n"
        "\n"
        "class C:\n"
        "    @nest_built\n"
        "    def work(self) -> int32:\n"
        "        return 17\n",
        _NESTED_GENERATOR.format("inner"), 6),
    # In a free function, at the function (the decorated def's own line).
    "nested_built_in_function": (
        "from tpy import int32\n"
        "from genmac_ import nest_built\n"
        "\n"
        "\n"
        "@nest_built\n"
        "def work() -> int32:\n"
        "    return 17\n",
        _NESTED_GENERATOR.format("inner"), 6),
    # A line-less generator method returning a value is refused at its
    # class, not at its quote's statement line.
    "synthesized_generator_returns": (
        "from typing import Iterator\n"
        "from tpy import int32\n"
        "from genmac_ import returns_in_generator\n"
        "\n"
        "\n"
        "@returns_in_generator\n"
        "class C:\n"
        "    pass\n",
        "Generator function 'items' cannot use 'return' with a value", 7),
    # An `@overload` implementation whose `@auto_readonly` clones a macro
    # makes yield one of: its return is checked as a generator's.
    "overload_clone_yields": (
        "from typing import Iterator, overload\n"
        "from tpy import int32, auto_readonly\n"
        "from genmac_ import yield_first\n"
        "\n"
        "class C:\n"
        "    ns: list[int32]\n"
        "    def __init__(self) -> None:\n"
        "        self.ns = [1, 2]\n"
        "\n"
        "    @overload\n"
        "    def __iter__(self) -> Iterator[int32]: ...\n"
        "    @overload\n"
        "    def __iter__(self, extra: int32) -> Iterator[int32]: ...\n"
        "    @yield_first\n"
        "    @auto_readonly\n"
        "    def __iter__(self, extra: int32 = 0) -> int32 | Iterator[int32]:\n"
        "        return iter(self.ns)\n",
        "Generator method must have return type 'Iterator[T]', got "
        "'Iterator[int32] | int32'", 16),
    # A generator `__init__` a class macro builds with `ast.function` (no
    # line of its own) is refused at its class.
    "synthesized_generator_init": (
        "from genmac_ import bad_init\n"
        "\n"
        "\n"
        "@bad_init\n"
        "class C:\n"
        "    pass\n",
        "'__init__' cannot be a generator method", 5),
}


@pytest.mark.parametrize("shape", sorted(_GEN_MAINS))
def test_generator_refusals_after_expansion(tmp_path, shape):
    main, message, line = _GEN_MAINS[shape]
    for name, text in {"genmac_.py": _GEN_MAC, "main.py": main}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == message, str(err.value)
    if line is not None:
        assert err.value.loc.line == line


_ORDER_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,\n"
    "                            builder_method, builder_terminal, types)\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        self.value = 0\n"
    "\n"
    "    @builder_method\n"
    "    def configure(self, ctx, args):\n"
    "        self.value = 41\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        name = ctx.fresh_module_name('made')\n"
    "        ctx.emit_function(name, [], types.int32,\n"
    "                          [ast.return_(ast.int_lit(self.value))])\n"
    "        ctx.replace_call(name, MacroArgs())\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_TRACE_BODY = "m = Make()\nm.configure()\nx = m.build()\nprint(x)\n"

# Builder calls no import stamp names: a call before the star import that
# would bind the name, a call after a star import exporting nothing, and an
# unparsable subscription are ordinary calls, refused as calls of an unknown
# function. The two star-import rows name 'pub' for a name not yet bound
# there (BUGS.md#builder-unbound-name-wrong-module-message).
# (main, pub, error, line)
_NOT_TRACED = {
    # The star import comes after the call.
    "before_star_import": (
        _TRACE_BODY + "from pub import *\n",
        "from ordmac import Make\n__all__ = ['Make']\n",
        "Unknown function 'Make' in module 'pub'", 1),
    # A star import exporting nothing; the named import comes after.
    "empty_all_star_then_named": (
        "from pub import *\n" + _TRACE_BODY + "from pub import Make\n",
        "from ordmac import Make\n__all__ = []\n",
        "Unknown function 'Make' in module 'pub'", 2),
    # An unparsable subscription.
    "unparsable_subscription": (
        "from tpy import int32\nfrom ordmac import Make\n\n\n"
        "def select() -> int32:\n    return 0\n\n\n"
        "m = Make[list[int32], select()]()\nm.configure()\nx = m.build()\n"
        "print(x)\n",
        None, "Unknown function 'Make' in module 'ordmac'", 9),
}


@pytest.mark.parametrize("shape", sorted(_NOT_TRACED))
def test_builder_call_without_import_stamp_is_an_ordinary_call(
        tmp_path, shape):
    main, pub, message, line = _NOT_TRACED[shape]
    files = {"ordmac.py": _ORDER_MAC, "main.py": main}
    if pub is not None:
        files["pub.py"] = pub
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == message, str(err.value)
    assert err.value.loc.line == line


class _TopLevelBuilderPlugin(FrontendPlugin):
    """Lowers `unit.mini` to module-level `m = Make(); m.configure();
    v = m.build()` and `def fetch() -> int32: return v`; its calls carry
    no import stamp of the parser's."""
    name = "mini"
    extensions = (".mini",)

    def parse(self, ctx, module_name, file_path):
        def loc(k):
            return Loc(file_path, k, 1, k, 10, "mini")
        imports = (
            FromImport(module="ordmac", names=(ImportName("Make", "Make"),),
                       loc=loc(1)),
            FromImport(module="tpy", names=(ImportName("int32", "int32"),),
                       loc=loc(1)))
        stmts = (
            VarDecl(name="m", init=Call(callee=Name("Make"), loc=loc(2)),
                    loc=loc(2)),
            ExprStmt(value=Call(callee=Attr(Name("m"), "configure"),
                                loc=loc(3)), loc=loc(3)),
            VarDecl(name="v", init=Call(callee=Attr(Name("m"), "build"),
                                        loc=loc(4)), loc=loc(4)))
        func = Function(name="fetch", return_type=NamedType(name="int32"),
                        body=(Return(value=Name("v"), loc=loc(5)),),
                        loc=loc(5))
        return FrontendOutput(FrontendModule(
            qname=module_name, source_language="mini", imports=imports,
            top_level_stmts=stmts, functions=(func,)))


def test_frontend_top_level_builder_call_traces(tmp_path):
    """A plugin module's top-level builder call traces as the written one
    does: the built function returns the configured 41."""
    (tmp_path / "ordmac.py").write_text(_ORDER_MAC)
    (tmp_path / "unit.mini").write_text("use\nstart\nconfigure\nbuild\n"
                                        "return\n")
    (tmp_path / "main.py").write_text("from unit import fetch\n"
                                      "print(fetch())\n")
    registry = FrontendRegistry()
    registry.register(_TopLevelBuilderPlugin({}))
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS),
                        frontend_registry=registry)
    compiler.compile()
    _header, source = compiler.generate_code_to_strings(compiler.modules["unit"])
    assert "return 41;" in source, source


def test_discarded_sub_builder_in_unpack_must_be_assigned(tmp_path):
    """A `@builder_returns` result an `_` element discards gets the
    single assignment's refusal, at its line."""
    (tmp_path / "main.py").write_text(
        "from argparse import ArgumentParser\n"
        "p = ArgumentParser()\n"
        "_, n = p.add_subparsers(), 1\n"
        "a = p.parse_args([])\n"
        "print(n)\n")
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == (
        "@builder_returns method 'argparse.ArgumentParser.add_subparsers' "
        "must be assigned to a name"), str(err.value)
    assert err.value.loc.line == 3


class _LinelessGeneratorPlugin(FrontendPlugin):
    """Lowers `unit.mini` to `def fetch() -> Iterator[int32]: return 12`
    (the def given no location, its `return` line 5) decorated by a
    function macro that makes it a generator."""
    name = "mini"
    extensions = (".mini",)
    decorator_manifest = (DecoratorEntry("genmac2.gen", DecoratorRoute.MACRO,
                                         ("function",)),)

    def parse(self, ctx, module_name, file_path):
        def loc(k):
            return Loc(file_path, k, 1, k, 10, "mini")
        imports = (
            FromImport(module="tpy", names=(ImportName("int32", "int32"),),
                       loc=loc(1)),
            FromImport(module="typing",
                       names=(ImportName("Iterator", "Iterator"),), loc=loc(1)),
            FromImport(module="genmac2", names=(ImportName("gen", "gen"),),
                       loc=loc(1)))
        func = Function(
            name="fetch",
            return_type=NamedType(name="Iterator", args=(
                TypeTypeArg(NamedType(name="int32")),)),
            body=(Return(value=IntLit(value=12), loc=loc(5)),),
            decorators=(Decorator(name="genmac2.gen", loc=loc(2)),))
        return FrontendOutput(FrontendModule(
            qname=module_name, source_language="mini", imports=imports,
            functions=(func,)))


def test_lineless_generator_return_at_its_statement(tmp_path):
    """A generator with no line of its own and no class reports a `return`
    with a value at the statement's own line."""
    (tmp_path / "genmac2.py").write_text(
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, function_macro\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def gen(ctx):\n"
        "    ctx.body.insert(0, ast.quote('yield 1')[0])\n")
    (tmp_path / "unit.mini").write_text("use\ngen\n\n\nreturn\n")
    (tmp_path / "main.py").write_text("from unit import fetch\nprint(fetch())\n")
    registry = FrontendRegistry()
    registry.register(_LinelessGeneratorPlugin({}))
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS),
                        frontend_registry=registry)
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == ("Generator function 'fetch' cannot use "
                              "'return' with a value")
    assert err.value.loc.line == 5


def test_installed_token_def_refused_without_formatting_its_name(tmp_path):
    """A class macro handing over a def an analyzed module installed under a
    handle token: the refusal says a generated function (reading the token
    as text would itself be an error)."""
    mac = ("__tpy__ = {'mod': 'macro'}\n"
           "from tpyc.macro_api import ast, class_macro, function_macro\n"
           "saved = []\n"
           "\n"
           "\n"
           "@function_macro\n"
           "def make(ctx):\n"
           "    f = ast.fresh_tmp('inner')\n"
           "    ctx.body[:] = ast.quote('def F() -> int32: return 7\\nreturn F()', names={'F': f})\n"
           "    saved.append(ctx.body[0].func)\n"
           "\n"
           "\n"
           "@class_macro\n"
           "def install(cls):\n"
           "    f = saved[0]\n"
           "    f.overload_stub = f\n"
           "    cls.add_method(f)\n")
    dep = ("from tpy import int32\n"
           "from hmac_ import make\n"
           "\n"
           "\n"
           "@make\n"
           "def get() -> int32:\n"
           "    return 0\n")
    main = ("from dep import get\n"
            "from hmac_ import install\n"
            "\n"
            "@install\n"
            "class Destination:\n"
            "    pass\n")
    for name, text in {"hmac_.py": mac, "dep.py": dep, "main.py": main}.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    with pytest.raises(SemanticError) as err:
        compiler.compile()
    assert str(err.value) == _refused("install", "a generated function",
                                      "overload"), str(err.value)
    assert err.value.loc.line == 5


_DECLARED_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, class_macro, types)\n"
    "\n"
    "_DECLARED = (\n"
    "    '@overload\\ndef pick(self, n: int32) -> int32: ...',\n"
    "    '@overload\\ndef pick(self, n: str) -> str: ...',\n"
    "    'def pick(self, n: int32 | str) -> int32 | str:\\n    return n',\n"
    "    '@auto_readonly\\ndef both(self) -> int32:\\n    return 12',\n"
    "    '@dispatch\\ndef twice(self, n: int32) -> int32:\\n    return n * 2',\n"
    "    '@dispatch\\ndef twice(self, n: str) -> str:\\n    return n + n',\n"
    ")\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def add_declared(cls):\n"
    "    for text in _DECLARED:\n"
    "        cls.add_method(ast.quote_fun(text))\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        ctx.emit_record('Built', [], [ast.quote_fun(t) for t in _DECLARED])\n"
    "        name = ctx.emit_function('made', [], types.int32,\n"
    "                                 [ast.return_(ast.int_lit(17))])\n"
    "        ctx.replace_call(name, args)\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_DECLARED_MAIN = (
    "from tpy import int32\n"
    "from declmac import Make, add_declared\n"
    "\n"
    "\n"
    "@add_declared\n"
    "class Added:\n"
    "    def __init__(self) -> None:\n"
    "        pass\n"
    "\n"
    "\n"
    "def work() -> int32:\n"
    "    m = Make()\n"
    "    n = m.build()\n"
    "    return n\n"
    "\n"
    "\n"
    "print(work(), Added().pick(17), Added().both())\n")


def test_declared_links_are_derived_on_both_routes(tmp_path, monkeypatch):
    """Quoted `@overload` stubs with their implementation, an
    `@auto_readonly` method and a `@dispatch` pair, handed over by a class
    macro and by a builder record: each dispatch copy links to the very
    stub it was declared by, the mutable twin to its const twin, and the
    `@dispatch` variants to nothing, as the expansion derives them."""
    stubs_in: dict[str, list[TpyFunction]] = {}
    copy_sets = TypeRegistrar.copy_overload_sets

    def capture(self, defs, record=None):
        if record is not None:
            stubs_in[record.name.rsplit(".", 1)[-1]] = [
                d for d in defs if d.name == "pick"
                and d.overload_form is OverloadForm.OVERLOAD]
        return copy_sets(self, defs, record)

    monkeypatch.setattr(TypeRegistrar, "copy_overload_sets", capture)
    compiler = _compile(tmp_path, {"declmac.py": _DECLARED_MAC,
                                   "main.py": _DECLARED_MAIN})
    records = {r.name.rsplit(".", 1)[-1]: r
               for r in compiler.modules["main"].ast.all_records()}
    built = next(n for n in records if "Built" in n)
    for name in ("Added", built):
        methods = records[name].methods
        declared = [d for d in stubs_in[name] if not d.body]
        assert len(declared) == 2, name
        # The stubs themselves give way to the implementation's copies.
        copies = [m for m in methods if m.name == "pick"]
        assert len(copies) == 2, name
        for copy_, stub in zip(copies, declared):
            assert copy_.overload_stub is stub, name
            assert ([t for _, t in copy_.params]
                    == [t for _, t in stub.params])
        both = [m for m in methods if m.name == "both"]
        mutable = next(m for m in both if m.is_auto_readonly_mutable_clone)
        const = next(m for m in both if m is not mutable)
        assert mutable.clone_of is const and const.declared_readonly
        twice = [m for m in methods if m.name == "twice"]
        assert len(twice) == 2 and twice[0] is not twice[1]
        assert all(m.overload_form is OverloadForm.DISPATCH
                   and m.overload_stub is None for m in twice)


def _chain_dep() -> str:
    lines = ["from tpy import ValueType, int32", "from ovmac import capture", "",
             "", "def a0() -> int32:", "    return 17"]
    for k in range(1, 201):
        lines += ["", "", f"def a{k}() -> int32:", f"    return a{k - 1}()"]
    lines += ["", "", "class V(ValueType):", "    n: int32", "",
              "    def __init__(self) -> None:", "        self.n = a200()", "",
              "", "@capture", "def base() -> V:", "    def inner() -> V:",
              "        return V()", "    return inner()", ""]
    return "\n".join(lines)


_OVERLOAD_DEFAULT_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro, function_macro\n"
    "saved = []\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def capture(ctx):\n"
    "    saved.append(ctx.body[0])\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def install(cls):\n"
    "    arg = saved[0].func.body[0].value\n"
    "    m = ast.quote_fun('def read(self, n: tuple[int32, int32] = (ARG, 1)) -> int32:\\n'\n"
    "                      '    return n[0].n', names={'ARG': arg})\n"
    "    m.params = list(cls._record.methods[0].params)\n"
    "    cls.add_method(m)\n")

_OVERLOAD_DEFAULT_MAIN = (
    "from typing import overload\n"
    "from tpy import int32\n"
    "from ovdep import V, base\n"
    "from ovmac import install\n"
    "\n"
    "\n"
    "@install\n"
    "class Box:\n"
    "    @overload\n"
    "    def read(self, n: tuple[V, int32] = (V(), 1)) -> int32: ...\n"
    "\n"
    "\n"
    "print(Box().read(), base().n)\n")


def test_overload_default_holds_no_analyzed_constructor(tmp_path, monkeypatch):
    """An overload implementation's default holding a constructor call a
    macro kept from a module analyzed since (its callee 200 calls deep):
    neither the default nor an overload copy's holds the analyzed callee."""
    entering: list[object] = []
    copy_sets = TypeRegistrar.copy_overload_sets

    def capture(self, defs, record=None):
        if record is not None and record.name.endswith("Box"):
            entering.extend(d.defaults[0] for d in defs
                            if d.name == "read" and d.body and d.defaults)
        return copy_sets(self, defs, record)

    monkeypatch.setattr(TypeRegistrar, "copy_overload_sets", capture)
    compiler = _compile(tmp_path, {"ovmac.py": _OVERLOAD_DEFAULT_MAC,
                                   "ovdep.py": _chain_dep(),
                                   "main.py": _OVERLOAD_DEFAULT_MAIN})
    assert len(entering) == 1
    record = next(r for r in compiler.modules["main"].ast.all_records()
                  if r.name.endswith("Box"))
    base = next(f for f in compiler.modules["ovdep"].ast.functions
                if f.name == "base")
    analyzed = base.body[0].func.body[0].value
    copies = [m for m in record.methods if m.overload_stub is not None]
    assert copies
    assert analyzed.resolved_function_info is not None
    assert entering[0].elements[0].resolved_function_info is None
    for copy_ in copies:
        # The copy's own default, not the implementation's entering it.
        assert copy_.defaults[0] is not entering[0]
        ctor = copy_.defaults[0].elements[0]
        assert ctor is not entering[0].elements[0]
        assert ctor is not analyzed
        assert ctor.resolved_function_info is None
    # The call omitting the argument passes the default: `V()`, whose
    # field is the chain's 17 (run: macros/macro_generator_kind
    # `overload_default 17 17 17`).
    _header, source = compiler.generate_code_to_strings(compiler.modules["main"])
    assert ("Box().read(::std::tuple<::tpyapp::ovdep::V, ::std::int32_t>"
            "{::tpyapp::ovdep::V(), 1})") in source


_RECORD_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import (TypeInfo, ast, builder_macro,\n"
    "                            builder_terminal, function_macro, types)\n"
    "saved = []\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def capture(ctx):\n"
    "    saved.append(ctx.body[0])\n"
    "\n"
    "\n"
    "@builder_macro\n"
    "class Make:\n"
    "    def __init__(self, ctx, args):\n"
    "        pass\n"
    "\n"
    "    @builder_terminal\n"
    "    def build(self, ctx, args):\n"
    "        name = ctx.emit_function('wrapped', [], types.int32,\n"
    "                                 [saved[0]] + ast.quote('return inner()'))\n"
    "        placed = ctx._expander.module.functions[-1]\n"
    "        original = saved[0].func.body[0].value\n"
    "        copied = placed.body[0].func.body[0].value\n"
    "        print('copied:', copied is not original,\n"
    "              original.static_call_owner, copied.static_call_owner)\n"
    "        ctx.replace_call(name, args)\n"
    "        return TypeInfo.from_tpy_type(types.int32)\n")

_RECORD_DEP = (
    "from tpy import int32\n"
    "from recmac import capture\n"
    "\n"
    "\n"
    "class Box:\n"
    "    @staticmethod\n"
    "    def seven() -> int32:\n"
    "        return 7\n"
    "\n"
    "\n"
    "@capture\n"
    "def base() -> int32:\n"
    "    def inner() -> int32:\n"
    "        return Box.seven()\n"
    "    return inner()\n")

_RECORD_MAIN = (
    "from tpy import int32\n"
    "from recdep import Box, base\n"
    "from recmac import Make\n"
    "\n"
    "\n"
    "def work() -> int32:\n"
    "    m = Make()\n"
    "    n = m.build()\n"
    "    return n\n"
    "\n"
    "\n"
    "print(base(), work())\n")


def test_placed_copy_refers_to_the_callee_record(tmp_path, capsys):
    """A kept nested def calling a record's method, placed by a builder: as
    installed it is a copy nothing has analyzed, and its own analysis names
    the `RecordInfo` and `FunctionInfo` the original's names."""
    compiler = _compile(tmp_path, {
        "recmac.py": _RECORD_MAC, "recdep.py": _RECORD_DEP,
        "main.py": _RECORD_MAIN})
    assert "copied: True None None" in capsys.readouterr().out

    def call_in(module: str, name: str) -> TpyMethodCall:
        func = next(f for f in compiler.modules[module].ast.functions
                    if name in f.name)
        return func.body[0].func.body[0].value

    original, placed = call_in("recdep", "base"), call_in("main", "wrapped")
    assert placed is not original
    assert type(original.static_call_owner) is RecordInfo
    assert placed.static_call_owner is original.static_call_owner
    assert placed.resolved_function_info is original.resolved_function_info


def test_macro_expression_copies_refer_to_registry_records():
    """`ast.clone` and a `quote_expr` fill copy an analyzed expression but
    keep the function its call resolved to (a copy that did not would
    copy the callee's body and its call chain)."""
    callee = FunctionInfo(name="callee", params=[], return_type=None)
    call = TpyCall(func=TpyName(name="callee"), args=[])
    call.resolved_function_info = callee
    cloned = macro_ast.clone(call)
    filled = macro_ast.quote_expr("EXPR + 1", names={"EXPR": call}).left
    for copied in (cloned, filled):
        assert copied is not call
        assert copied.resolved_function_info is callee
    # A static call's owner record is referred to, not copied.
    owner = RecordInfo(name="Box", fields=[])
    static = TpyMethodCall(obj=TpyName(name="Box"), method="seven", args=[])
    static.static_call_owner = owner
    for copied in (macro_ast.clone(static),
                   macro_ast.quote_expr("EXPR", names={"EXPR": static})):
        assert copied is not static
        assert copied.static_call_owner is owner


_COPY_SITES_ALLOWLIST = Path(__file__).parent / "ratchet_node_copies.txt"


def test_node_copies_are_reviewed():
    """A def is copied only by `fresh_copy`: every other copy call in tpyc/
    is on the reviewed list."""
    known = {line for line in _COPY_SITES_ALLOWLIST.read_text().splitlines()
             if line and not line.startswith("#")}
    actual = set()
    for rel, tree in _sources().items():
        owner = _enclosing(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if ((isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                 and f.value.id == "copy" and f.attr in ("copy", "deepcopy"))
                    or (isinstance(f, ast.Name) and f.id == "deepcopy")):
                actual.add(f"{rel}\t{owner[node]}")
    new = sorted(actual - known)
    gone = sorted(known - actual)
    assert not new, ("copy calls not on the reviewed list (a def is copied "
                     "by `fresh_copy` / `fresh_def`):\n  " + "\n  ".join(new))
    assert not gone, (f"{_COPY_SITES_ALLOWLIST.name} lists copies that no "
                      "longer occur; delete them:\n  " + "\n  ".join(gone))


_ENTER_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, function_macro\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def enter_self(ctx):\n"
    "    ctx.body[:] = ast.quote('return self.p')\n")

_MANAGERS = (
    "from typing import Iterator\n"
    "from tpy import int32\n"
    "from entermac import enter_self\n"
    "\n"
    "\n"
    "class Res:\n"
    "    v: int32\n"
    "\n"
    "    def __init__(self, v: int32) -> None:\n"
    "        self.v = v\n"
    "\n"
    "\n"
    "SHARED = Res(7)\n"
    "\n"
    "\n"
    "class Rewritten:\n"
    "    p: Res\n"
    "\n"
    "    def __init__(self) -> None:\n"
    "        self.p = Res(3)\n"
    "\n"
    "    @enter_self\n"
    "    def __enter__(self) -> Res:\n"
    "        return SHARED\n"
    "\n"
    "    def __exit__(self, et, ev, tb) -> None:\n"
    "        pass\n"
    "\n"
    "\n"
    "class CM[T]:\n"
    "    tag: T\n"
    "\n"
    "    def __init__(self, tag: T) -> None:\n"
    "        self.tag = tag\n"
    "\n"
    "    def __enter__(self) -> Res:\n"
    "        return SHARED\n"
    "\n"
    "    def __exit__(self, et, ev, tb) -> None:\n"
    "        pass\n"
    "\n"
    "\n"
    "class Plain:\n"
    "    n: int32\n"
    "\n"
    "    def __init__(self) -> None:\n"
    "        self.n = 0\n"
    "\n"
    "    def __enter__(self) -> Res:\n"
    "        return SHARED\n"
    "\n"
    "    def __exit__(self, et, ev, tb) -> None:\n"
    "        pass\n")

_MANAGER_USERS = (
    "from typing import Iterator\n"
    "from tpy import int32\n"
    "from managers import CM, Plain, Rewritten\n"
    "\n"
    "\n"
    "def rewritten() -> Iterator[int32]:\n"
    "    with Rewritten() as r:\n"
    "        yield r.v\n"
    "\n"
    "\n"
    "def generic() -> Iterator[int32]:\n"
    "    with CM(1) as r:\n"
    "        yield r.v\n"
    "\n"
    "\n"
    "def plain() -> Iterator[int32]:\n"
    "    with Plain() as r:\n"
    "        yield r.v\n"
    "\n"
    "\n"
    "for v in rewritten():\n"
    "    print(v)\n")


def _with_verdicts(compiler: Compiler) -> dict[str, list[bool]]:
    def walk(stmts: list[TpyStmt], out: list[bool]) -> None:
        for s in stmts:
            if isinstance(s, TpyWith):
                out.extend(i.manager_owns_enter_result for i in s.items)
            for b in s.sub_bodies():
                walk(b, out)
    verdicts = {}
    for f in compiler.modules["main"].ast.functions:
        out: list[bool] = []
        walk(f.body or [], out)
        if out:
            verdicts[f.name] = out
    return verdicts


def test_enter_self_borrow_is_decided_on_the_expanded_body(tmp_path):
    # An importer reads the verdict of a macro-rewritten `__enter__` (it now
    # lends `self.p`), and a generic manager's instantiation reads the same
    # verdict as its non-generic twin.
    compiler = _compile(tmp_path, {"entermac.py": _ENTER_MAC,
                                   "managers.py": _MANAGERS,
                                   "main.py": _MANAGER_USERS})
    verdicts = _with_verdicts(compiler)
    assert verdicts["rewritten"] == [True]
    assert verdicts["generic"] == verdicts["plain"] == [False]



def test_enter_self_borrow_read_during_expansion_is_not_final(tmp_path, monkeypatch):
    seen: list[str] = []
    expand = SemanticAnalyzer.expand_bodies

    def reading_expand(self, module):
        info = self.ctx.registry.get_record("Rewritten")
        if self.ctx.module_name == "managers" and info is not None:
            enter = info.methods["__enter__"][0]
            with pytest.raises(FactNotFinal, match="returns_self_borrow"):
                enter.returns_self_borrow
            seen.append("read")
        expand(self, module)

    monkeypatch.setattr(SemanticAnalyzer, "expand_bodies", reading_expand)
    _compile(tmp_path, {"entermac.py": _ENTER_MAC, "managers.py": _MANAGERS,
                        "main.py": _MANAGER_USERS})
    assert seen == ["read"]


_WARNED = (
    "from tpy import auto_readonly, int32\n"
    "\n"
    "\n"
    "class Reader:\n"
    "    n: int32\n"
    "\n"
    "    @auto_readonly\n"
    "    def get(self) -> int32:\n"
    "        if self.n < 0:\n"
    "            raise ValueError('neg') from None\n"
    "        return self.n\n")


def test_prepared_layer_reports_a_clone_warning_once(tmp_path):
    # `get` is analyzed once per `@auto_readonly` clone; `finish` then
    # fails at discovery, before the workspace step collapses the repeat.
    (tmp_path / "warned.py").write_text(_WARNED)
    (tmp_path / "main.py").write_text("import warned\nimport missing_mod_xyz\n")
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    compiler.prepare([["warned"]])
    assert len(_reported(compiler, "from None")) == 1
    with pytest.raises(CompileError, match="missing_mod_xyz"):
        compiler.finish()
    assert len(_reported(compiler, "from None")) == 1


def _reported(compiler: Compiler, text: str) -> list[str]:
    return [line for _, line in format_diagnostics(
        compiler, compiler.modules.values()) if text in line]


_SINK_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, function_macro\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def sink(ctx):\n"
    "    ctx.body[1:1] = ast.quote('xs.append(v)')\n")

_SINKS = (
    "from tpy import int32\n"
    "from addsink import sink\n"
    "\n"
    "\n"
    "@sink\n"
    "def first[T](v: T) -> int32:\n"
    "    xs: list[T] = []\n"
    "    return len(xs)\n"
    "\n"
    "\n"
    "@sink\n"
    "def second[T](v: T) -> int32:\n"
    "    xs: list[T] = []\n"
    "    return len(xs)\n")


def test_repeated_copy_obligations_stay_stored_until_promoted(tmp_path):
    # Both generics copy at the one fragment location, so their hedges are
    # identical; each must stay in the stored list for the workspace step
    # to promote by identity.
    (tmp_path / "addsink.py").write_text(_SINK_MAC)
    (tmp_path / "sinks.py").write_text(_SINKS)
    (tmp_path / "main.py").write_text("import sinks\n")
    compiler = Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))
    compiler.prepare([["sinks"]])
    analyzer = compiler.modules["sinks"].analyzer
    assert analyzer is not None
    obligations = analyzer.ctx.own_copy_obligations
    assert len(obligations) == 2
    stored = analyzer.ctx.diagnostics
    assert all(any(d is o.diag for d in stored) for o in obligations)
    assert len(_reported(compiler, "may copy T")) == 1


def test_repeated_copy_warning_at_copyable_types_reported_once(tmp_path):
    # The passing twin of error_function_macro_phase_copy_obligation: no
    # instantiation promotes either hedge, so the compile succeeds and the
    # two identical warnings report as one.
    (tmp_path / "addsink.py").write_text(_SINK_MAC)
    (tmp_path / "sinks.py").write_text(_SINKS)
    (tmp_path / "main.py").write_text(
        "import sinks\n"
        "print(sinks.first(1))\n"
        "print(sinks.second('a'))\n")
    compiler = _compile(tmp_path, {})
    assert not any(" error: " in line for _, line in format_diagnostics(
        compiler, compiler.modules.values()))
    assert len(_reported(compiler, "may copy T")) == 1
