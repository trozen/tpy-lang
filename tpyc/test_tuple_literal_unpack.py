"""Tuple-literal unpack lowering (`sema/desugar_tuple_unpack.py`) + the
residual copy warning (sema).

The aliasing behavior of the lowering is exercised end-to-end by the snippet
cases under tests/cases/tuple/ and tests/cases/async/, its order against
macros by tests/cases/macros/expanded_tuple_assign. These unit tests pin the
shape: the parser keeps one `TpyTupleUnpack` with a sequence stamp, and after
expansion a flat tuple-literal unpack is per-element single-assigns at both
function-body and module top level; non-flat forms (name source, arity
mismatch) keep TpyTupleUnpack."""

from . import get_lib_dir
from .compiler import Compiler
from .diagnostics import DiagnosticLevel
from .parse.nodes import TpyTupleLiteral, TpyTupleUnpack, TpyVarDecl
from .parse.parser import FragmentParser, Parser
from .sema.desugar_tuple_unpack import desugar_tuple_literal_unpacks

_STDLIB_DIRS = [get_lib_dir() / "tpy"]


def _compile(source: str):
    compiler = Compiler.from_source(source, lib_dirs=_STDLIB_DIRS)
    modules = compiler.compile()
    return compiler, modules


def _entry(modules):
    return [m for m in modules if m.is_entry_point][0]


def _entry_body(modules, func_name: str):
    fn = [f for f in _entry(modules).ast.functions if f.name == func_name][0]
    return fn.body


def _warnings(modules) -> list[str]:
    # Sema warnings are not aggregated onto the Compiler; they stay on each
    # module's own analyzer.
    return [d.message
            for m in modules
            if getattr(m, "analyzer", None) is not None
            for d in m.analyzer.diagnostics
            if d.level == DiagnosticLevel.WARNING]


def _lowered_top_level(source: str) -> list:
    module = Parser().parse(source)
    desugar_tuple_literal_unpacks(module, [])
    return module.top_level_stmts


def _names(stmts: list) -> list[str]:
    return [s.name for s in stmts if isinstance(s, TpyVarDecl)]


class TestParserKeepsTheUnpack:
    """The parser decides nothing: a macro sees the written statement."""

    def test_parser_emits_one_unpack_with_sequence_stamps(self):
        module = Parser().parse("a, b = 1, 2\nc, d = d, c\ne, f = g\n")
        stmts = module.top_level_stmts
        assert all(isinstance(s, TpyTupleUnpack) for s in stmts)
        assert isinstance(stmts[0].value, TpyTupleLiteral)
        # Only tuple-literal RHS are stamped, in source order.
        assert [s.parse_seq for s in stmts] == [0, 1, None]

    def test_fragment_unpack_is_unstamped(self):
        stmts = FragmentParser.parse_fragment("a, b = b, a", "statements")
        assert isinstance(stmts[0], TpyTupleUnpack)
        assert stmts[0].parse_seq is None


class TestPassNumbering:
    """Temps are numbered over the temp-producing unpacks, in source order;
    an unstamped one is numbered after them."""

    def test_direct_binds_take_no_number(self):
        stmts = _lowered_top_level("a, b = 1, 2\nc, d = d, c\n")
        assert _names(stmts) == ["a", "b", "__unpack_0_0", "__unpack_0_1",
                                 "c", "d"]

    def test_unstamped_unpack_numbered_after_written_ones(self):
        module = Parser().parse("a, b = b, a\n")
        quoted = FragmentParser.parse_fragment("c, d = d, c", "statements")
        module.top_level_stmts[:0] = quoted
        desugar_tuple_literal_unpacks(module, [])
        assert [n for n in _names(module.top_level_stmts)
                if n.startswith("__unpack_")] == [
            "__unpack_1_0", "__unpack_1_1", "__unpack_0_0", "__unpack_0_1"]

    def test_target_read_by_an_element_takes_temps(self):
        # `a, b = 1, a` must evaluate the RHS before binding `a`.
        stmts = _lowered_top_level("a = 9\na, b = 1, a\n")
        assert _names(stmts) == ["a", "__unpack_0_0", "__unpack_0_1",
                                 "a", "b"]
        assert stmts[1].stands_for == "a"

    def test_declared_type_lands_on_the_target(self):
        module = Parser().parse("a, b = b, a\nc, d = 1, 2\n")
        marker = object()
        for stmt in module.top_level_stmts:
            stmt.declared_types[stmt.targets[0]] = marker
        desugar_tuple_literal_unpacks(module, [])
        typed = {s.name: s.type for s in module.top_level_stmts
                 if isinstance(s, TpyVarDecl)}
        assert typed["a"] is marker and typed["c"] is marker
        assert typed["b"] is None and typed["__unpack_0_0"] is None

    def test_arity_mismatch_keeps_the_unpack(self):
        stmts = _lowered_top_level("a, b = 1, 2, 3\n")
        assert isinstance(stmts[0], TpyTupleUnpack)


class TestDesugarShape:
    """A flat function-body tuple-literal unpack lowers to per-element
    single-assigns; other forms keep TpyTupleUnpack."""

    def test_flat_function_body_unpack_desugars(self):
        # An element that can raise/suspend (here a constructor call) takes the
        # temp form: evaluate all elements first, then bind.
        _, modules = _compile(
            "from tpy import int32\n"
            "def f() -> None:\n"
            "    a, b = (int32(1), int32(2))\n"
            "    print(a)\n"
            "    print(b)\n"
        )
        body = _entry_body(modules, "f")
        assert not any(isinstance(s, TpyTupleUnpack) for s in body)
        # >= 4: two element temps plus two target binds.
        assert sum(isinstance(s, TpyVarDecl) for s in body) >= 4
        assert any(isinstance(s, TpyVarDecl) and s.name.startswith("__unpack_")
                   for s in body)

    def test_simple_literal_unpack_binds_directly(self):
        # All-literal RHS with no target read in it: no temps, just the two
        # target binds.
        _, modules = _compile(
            "def f() -> None:\n"
            "    a, b = (1, 2)\n"
            "    print(a)\n"
            "    print(b)\n"
        )
        body = _entry_body(modules, "f")
        decls = [s for s in body if isinstance(s, TpyVarDecl)]
        assert {d.name for d in decls if d.name in ("a", "b")} == {"a", "b"}
        assert not any(d.name.startswith("__unpack_") for d in decls)

    def test_swap_uses_temps(self):
        # A target read in the RHS (swap) needs the all-then-bind temp form.
        _, modules = _compile(
            "def f() -> None:\n"
            "    a = 1\n"
            "    b = 2\n"
            "    a, b = (b, a)\n"
            "    print(a)\n"
            "    print(b)\n"
        )
        body = _entry_body(modules, "f")
        assert any(isinstance(s, TpyVarDecl) and s.name.startswith("__unpack_")
                   for s in body)

    def test_module_level_unpack_desugars(self):
        # A module-level flat tuple-literal unpack desugars too: the global
        # single-assigns alias reference elements (CPython parity) and avoid
        # the global-unpack T*->T copy.
        _, modules = _compile(
            "from tpy import int32\n"
            "a, b = (int32(1), int32(2))\n"
            "print(a)\n"
        )
        top = _entry(modules).ast.top_level_stmts
        assert not any(isinstance(s, TpyTupleUnpack) for s in top)
        assert {s.name for s in top
                if isinstance(s, TpyVarDecl) and s.name in ("a", "b")} == {"a", "b"}

    def test_name_source_unpack_not_desugared(self):
        # Only a tuple-LITERAL RHS desugars; a name source keeps the node.
        _, modules = _compile(
            "from tpy import int32\n"
            "def f(t: tuple[int32, int32]) -> None:\n"
            "    a, b = t\n"
            "    print(a)\n"
            "    print(b)\n"
        )
        body = _entry_body(modules, "f")
        assert any(isinstance(s, TpyTupleUnpack) for s in body)


class TestResidualCopyWarning:
    """Module-level tuple-literal unpacks lower to aliasing single-assigns,
    so the sema copy warning does not fire on them."""

    def test_module_level_reference_unpack_aliases_no_warning(self):
        # Reference elements now alias via the desugar; the residual-copy
        # warning must NOT fire (the old residual is fixed at module scope).
        _, modules = _compile(
            "from tpy import int32\n"
            "class C:\n"
            "    n: int32\n"
            "    def __init__(self, n: int32) -> None:\n"
            "        self.n = n\n"
            "g0 = C(1)\n"
            "g1 = C(2)\n"
            "a, b = (g0, g1)\n"
        )
        warns = _warnings(modules)
        assert not any("copies reference-type element" in w for w in warns), warns
        top = _entry(modules).ast.top_level_stmts
        assert not any(isinstance(s, TpyTupleUnpack) for s in top)

    def test_module_level_value_unpack_does_not_warn(self):
        # Value-type elements copy correctly either way -- no warning.
        _, modules = _compile(
            "from tpy import int32\n"
            "a, b = (int32(1), int32(2))\n"
            "print(a)\n"
        )
        assert not any("copies reference-type element" in w
                       for w in _warnings(modules))
