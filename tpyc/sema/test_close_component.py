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
from ..parse.nodes import TpyStmt, TpyWith
from ..typesys import RecordInfo, TypeRegistry
from .analyzer import SemanticAnalyzer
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
    ("module_defs", "functions"), ("module_defs", "methods"),
    ("SemanticAnalyzer._const_value_type_members", "methods"),
    ("SemanticAnalyzer._decide_const_withheld", "methods"),
    ("SemanticAnalyzer._discard_genexpr_function", "functions"),
    ("SemanticAnalyzer._drain_deferred_sema_macros", "functions"),
    ("SemanticAnalyzer._drain_deferred_sema_macros", "methods"),
    ("SemanticAnalyzer._finalize_generic_recursive_aliases", "functions"),
    ("SemanticAnalyzer._finalize_generic_recursive_aliases", "methods"),
    ("SemanticAnalyzer._fix_recursive_optional_annotations", "functions"),
    ("SemanticAnalyzer._fix_recursive_optional_annotations", "methods"),
    ("SemanticAnalyzer._resolve_imported_aliases", "functions"),
    ("SemanticAnalyzer._resolve_imported_aliases", "methods"),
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
