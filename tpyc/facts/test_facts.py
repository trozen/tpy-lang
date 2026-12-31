"""Unit tests of the managed-fact mechanism (tpyc/facts) on a toy owner,
and of the compiler facts' publication over real compiles."""

from __future__ import annotations

import gc
import random
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tpyc import facts as F
from tpyc import get_lib_dir
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler
from tpyc.diagnostics import SemanticError
from tpyc.facts import (FactInvariantError, FactLog, FactNotFinal, Kind, Seal,
                        at_seal, fact, is_published, provides, solving)
from tpyc.facts.testing import fact_scope, publish_for_test
from tpyc.sema.record_traits import derive_record_traits
from tpyc.identity_map import IdentitySet
from tpyc.sema.context import PHASE_PHASE2_FIXPOINT
from tpyc.sema.type_ops import VALUE_TYPE_PROTOCOL
from tpyc.parse.nodes import TpyRecord
from tpyc.parse.parser import Parser
from tpyc.parse.resolve_refs import resolve_refs
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.typesys import INT32, FunctionInfo, NominalType, PtrType, RecordInfo, has_body

_STDLIB_DIRS = [get_lib_dir() / "tpy"]

MAY_INTERRUPT = FunctionInfo.may_interrupt
NOCOPY = RecordInfo.is_nocopy
SEND = RecordInfo.is_send


@dataclass(eq=False)
class Node:
    name: str
    seed: bool = False
    succ: list['Node'] = field(default_factory=list)

    @fact(Seal.TYPES, Kind.DERIVED)
    def reach(self) -> bool:  # type: ignore[empty-body]
        """A toy fact: seeded, or a successor reaches."""


@dataclass(eq=False)
class View:
    name: str
    canonical_fi: 'View | None' = None

    @property
    def root(self) -> 'View':
        return self.canonical_fi or self

    @fact(Seal.BODIES, Kind.BODY, forward_to_root=True)
    def rooted(self) -> bool:  # type: ignore[empty-body]
        """A toy fact forwarded to the root."""


REACH = Node.reach
ROOTED = View.rooted


@pytest.fixture(autouse=True)
def _compilation():
    # A solve belongs to the active compilation's fact state (`Compiler.facts`).
    with fact_scope():
        yield


def _rule(n: Node) -> dict:
    # Reach: seeded, or a successor reaches -- monotone from the seed.
    return {"reach": n.seed or any(s.reach for s in n.succ)}


@provides(REACH, ROOTED)
def _solve(nodes: list[Node], rule=_rule, seed=lambda n: {"reach": n.seed}) -> None:
    with solving((REACH,), nodes, seed, "types[test]") as work:
        work.solve(rule)
        work.publish_all()


def test_read_before_publish_raises() -> None:
    n = Node("a")
    with pytest.raises(FactNotFinal, match="node.reach.*read before it was published"):
        n.reach  # noqa: B018
    assert not isinstance(FactNotFinal("x"), AttributeError)
    # A getattr default must not swallow it.
    with pytest.raises(FactNotFinal):
        getattr(n, "reach", None)


def test_publish_once() -> None:
    n = Node("a")
    publish_for_test(n, reach=True)
    assert n.reach is True
    with pytest.raises(FactInvariantError, match="published twice"):
        publish_for_test(n, reach=False)


def test_non_fact_attribute_is_attribute_error() -> None:
    with pytest.raises(AttributeError):
        Node("a").nope  # noqa: B018


@pytest.mark.skipif(not F.FACT_CHECKS, reason="write guard is test-mode only")
def test_plain_assignment_refused_under_checks() -> None:
    n = Node("a")
    with pytest.raises(FactInvariantError, match="assigned outside its provider"):
        n.reach = True


_WINDOW_PROG = """\
from tpy import nosend, nosync


@nosend
@nosync
class Marked:
    n: int


class Plain:
    n: int


print(1)
"""


@pytest.mark.skipif(not F.FACT_CHECKS, reason="query guard is test-mode only")
def test_trait_query_in_open_window_raises() -> None:
    """While a module registers records it has not solved, every trait or
    conformance query raises, whatever it asks about -- a @nosend / @nosync
    record answered by its decorator included. Outside the window the same
    queries answer."""
    compiler = Compiler.from_source(_WINDOW_PROG, lib_dirs=_STDLIB_DIRS)
    compiler.compile()
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    ctx = entry.analyzer.ctx
    with activate_compiler(compiler):
        types = [NominalType(n, _module_qname=ctx.registry.get_record(n).qualified_name())
                 for n in ("Marked", "Plain")]
        queries = [q for t in types for q in (
            t.is_send, t.is_sync, lambda t=t: ctx.is_type_non_copyable(t),
            lambda t=t: ctx.non_copyable_cause(t),
            lambda t=t: entry.analyzer.protocols.type_conforms_to_protocol(
                t, VALUE_TYPE_PROTOCOL))]
        # Every override of the trait queries, not only a record's.
        ptr = PtrType(INT32)
        queries += [ptr.is_send, ptr.is_sync, INT32.is_send]
        assert [q() for q in queries[:2]] == [False, False]
        with F.trait_window(ctx.module_name):
            for q in queries:
                with pytest.raises(FactNotFinal, match="before its 'types' seal"):
                    q()


_RESOLVE_PROG = """\
from tpy import Send


class B:
    x: Send[list[int]]

    def __init__(self) -> None:
        self.x = [1]


print(len(B().x))
"""


def test_resolve_phase_is_outside_the_trait_window() -> None:
    """A written `Send[X]` is validated where it is resolved, asking X's
    trait: the module's resolve phase runs outside its trait window (the
    window opens at registration), so an imported X answers."""
    compiler = Compiler.from_source(_RESOLVE_PROG, lib_dirs=_STDLIB_DIRS)
    original = compiler._resolve_types_for_module
    seen: list[bool] = []

    def probe(compiled):
        seen.append(F.records_unsolved())
        return original(compiled)

    compiler._resolve_types_for_module = probe
    compiler.compile()
    assert seen and not any(seen)


def test_late_record_outside_a_builder_expansion_raises() -> None:
    """A record registered after its module's `types` seal belongs to a
    builder expansion's group; one with no group open is a compiler bug,
    never a record solved alone."""
    compiler = Compiler.from_source(_RESOLVE_PROG, lib_dirs=_STDLIB_DIRS)
    compiler.compile()
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    analyzer = entry.analyzer
    assert analyzer.ctx.types_sealed
    with activate_compiler(compiler):
        with pytest.raises(FactInvariantError, match="outside a builder expansion"):
            analyzer.registrar.register_record(TpyRecord(name="Stray", fields=[]))


@pytest.mark.skipif(not F.FACT_CHECKS, reason="write guard is test-mode only")
def test_delete_refused_under_checks() -> None:
    """A published fact is final: `del` raises, whether or not it was
    published yet."""
    n = Node("a")
    with pytest.raises(FactInvariantError, match="deleted"):
        del n.reach
    with fact_scope():
        publish_for_test(n, reach=True)
    with pytest.raises(FactInvariantError, match="deleted"):
        del n.reach
    assert n.reach is True


def test_chain_diamond_and_cycles() -> None:
    # chain a -> b -> c(seed); diamond d -> {e, f} -> g(seed); an unseeded
    # cycle h <-> i stays False; a seeded cycle j <-> k(seed) turns True.
    a, b, c = Node("a"), Node("b"), Node("c", seed=True)
    a.succ, b.succ = [b], [c]
    d, e, f, g = Node("d"), Node("e"), Node("f"), Node("g", seed=True)
    d.succ, e.succ, f.succ = [e, f], [g], [g]
    h, i = Node("h"), Node("i")
    h.succ, i.succ = [i], [h]
    j, k = Node("j"), Node("k", seed=True)
    j.succ, k.succ = [k], [j]
    nodes = [a, b, c, d, e, f, g, h, i, j, k]
    _solve(nodes)
    assert {n.name for n in nodes if n.reach} == {"a", "b", "c", "d", "e", "f", "g", "j", "k"}


def test_order_independent() -> None:
    def build() -> list[Node]:
        ns = [Node(str(x), seed=(x == 7)) for x in range(10)]
        for x in range(9):
            ns[x].succ = [ns[x + 1]]
        ns[9].succ = [ns[3]]          # a cycle 3..9 through the seed 7
        return ns
    expect = None
    for seed in range(5):
        ns = build()
        order = ns[:]
        random.Random(seed).shuffle(order)
        _solve(order)
        got = [n.reach for n in ns]
        expect = expect or got
        assert got == expect == [True] * 10


def test_provisional_only_inside_the_solve() -> None:
    a, b = Node("a"), Node("b", seed=True)
    a.succ = [b]
    with solving((REACH,), [a, b], lambda n: {"reach": n.seed}, "types[test]") as work:
        assert b.reach is True          # the provisional seed answers
        work.solve(_rule)
        assert list(work.edges[a]) == [b]
    with pytest.raises(FactNotFinal):
        a.reach  # noqa: B018


def test_forward_to_root() -> None:
    root = View("f")
    view = View("f", canonical_fi=root)
    with pytest.raises(FactNotFinal):
        view.rooted  # noqa: B018
    publish_for_test(view, rooted=True)   # lands on the root
    assert root.__dict__["rooted"] is True and "rooted" not in view.__dict__
    assert view.rooted is True
    later = View("f", canonical_fi=root)         # a view made after publication
    assert later.rooted is True


def test_publish_for_test_on_record_info() -> None:
    rec = publish_for_test(RecordInfo(name="R", fields=[]), is_nocopy=True,
                           is_send=False)
    assert rec.is_nocopy is True and rec.is_send is False
    with pytest.raises(FactNotFinal, match="record.sync"):
        rec.is_sync  # noqa: B018
    assert NOCOPY.attr == "is_nocopy" and SEND.owner is RecordInfo


def test_confirmation_sweep() -> None:
    # X = Y and Z, with Y and Z each depending on a leaf that comes later in
    # the order: the first run of X short-circuits on Y and never reads Z,
    # so its group is solved before Z's; only the closing sweep sees X turn.
    x, y, z, p, q = (Node(n) for n in "xyzpq")
    p.seed = q.seed = True

    def rule(n: Node) -> dict:
        if n is x:
            return {"reach": y.reach and z.reach}
        if n is y:
            return {"reach": p.reach}
        if n is z:
            return {"reach": q.reach}
        return {"reach": n.seed}

    _solve([x, y, z, p, q], rule, lambda n: {"reach": False})
    assert [n.reach for n in (x, y, z, p, q)] == [True] * 5


def test_solve_answers_only_its_own_thread_while_open() -> None:
    """A solve's provisional values answer the thread that opened it, while
    it is open: not another thread, even one running in the same
    compilation's context (`copy_context().run`), and not after it ends."""
    rec = RecordInfo(name="R", fields=[])
    with solving((SEND,), [rec], lambda _r: {"is_send": False}, "test") as work:
        assert rec.is_send is False
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(FactNotFinal):
                pool.submit(lambda: rec.is_send).result()
            with pytest.raises(FactNotFinal):
                pool.submit(copy_context().run, lambda: rec.is_send).result()
    assert not work.answers()
    with pytest.raises(FactNotFinal):
        rec.is_send  # noqa: B018


def test_default_fixture_raises_fact_not_final() -> None:
    """The stand-in compiler every unit test runs under has the real fact
    state, so an early read is a FactNotFinal there too -- never an
    AttributeError a `getattr` default would swallow."""
    rec = RecordInfo(name="R", fields=[])
    with pytest.raises(FactNotFinal):
        getattr(rec, "is_send", False)


def _stray_publisher(n: Node) -> None:
    REACH.publish(n, True)


@pytest.mark.skipif(not F.FACT_CHECKS, reason="provider check is test-mode only")
def test_publish_outside_the_provider_function_refused() -> None:
    """A function in the provider's module that is not the registered
    provider (nor called by it) cannot publish the fact."""
    n = Node("a")
    with pytest.raises(FactInvariantError, match="not by its provider .*_solve"):
        _stray_publisher(n)
    _solve([n])
    assert n.reach is False


def test_provider_layer_and_uniqueness() -> None:
    """A provider lives in sema or the driver, and a fact has one."""
    def stray() -> None: ...

    stray.__module__ = "tpyc.interop.extension"
    with pytest.raises(FactInvariantError, match="lives in sema or the driver"):
        provides(REACH)(stray)

    def other() -> None: ...

    other.__module__ = "tpyc.sema.other"
    with pytest.raises(FactInvariantError, match="already provided"):
        provides(REACH)(other)
    assert REACH.provider == __name__ and REACH.provider_function == "_solve"


@pytest.mark.parametrize("source", [
    "", "x = 1\ny = x\n", "async def f() -> None:\n    pass\n",
], ids=["empty", "class_free", "async_def"])
def test_standalone_analysis(source: str) -> None:
    """A bare `SemanticAnalyzer().analyze` with no compiler active opens a
    fact scope of its own, so the providers' solves run (an `async def`
    makes a frame solve with a subject)."""
    with activate_compiler(None):  # type: ignore[arg-type]
        module = Parser().parse(source, module_name="__main__")
        resolve_refs(module)
        SemanticAnalyzer().analyze(module)
        assert F.current_state() is None


def test_standalone_analysis_alias_refused() -> None:
    """A `type` alias body resolves in the component alias step, which a
    standalone `resolve_refs` has no compilation for: it is a located
    error, not a crash on the unresolved body."""
    with activate_compiler(None):  # type: ignore[arg-type]
        module = Parser().parse("type A = str\n", module_name="__main__")
        with pytest.raises(SemanticError, match="type alias 'A' needs a compilation"):
            resolve_refs(module)


_CASES = Path(__file__).resolve().parents[2] / "tests" / "cases"


@pytest.mark.parametrize("entry", [
    _CASES / "harness" / "stdlib_render" / "src" / "main.py",
    _CASES / "records" / "record_traits_definition_order" / "src" / "main.py",
    None,
], ids=["stdlib", "definition_order", "nested"])
def test_may_interrupt_covers_live_functions(entry: Path | None, tmp_path: Path) -> None:
    """The population is every FunctionInfo a compile leaves alive (`gc`),
    views included, not a list the publisher walks: each root with a source
    body, in a module whose analysis finished, has `may_interrupt`
    published, and the accessor answers every one -- a view through its
    root, a function with no body to analyze (field constructors, decorator
    markers, synthesized members, bindings, accessors) from its
    declaration."""
    if entry is None:
        entry = tmp_path / "main.py"
        entry.write_text(_NESTED_PROG)
    elif (entry.parent / "part_builder.py").exists():
        # argparse writes its errors with `print(file=)`, not supported yet.
        source, entry = entry, tmp_path / "case" / "main.py"
        shutil.copytree(source.parent, entry.parent)
        kept = [line for line in source.read_text().splitlines() if "part_builder" not in line]
        entry.write_text("\n".join(kept) + "\n")
    gc.collect()
    before = IdentitySet(o for o in gc.get_objects() if isinstance(o, FunctionInfo))
    compiler = Compiler(entry, lib_dirs=_STDLIB_DIRS)
    compiler.compile()
    finished = {m.analyzer.ctx.module_name for m in compiler.modules.values()
                if m.analyzer is not None
                and m.analyzer.ctx.completed_phase == PHASE_PHASE2_FIXPOINT}
    with activate_compiler(compiler):
        live = [o for o in gc.get_objects()
                if isinstance(o, FunctionInfo) and o not in before]
        bodied = [fi for fi in live if fi.root is fi and fi.body is not None
                  and has_body(fi.body)
                  and fi.originating_module in finished]
        # A nested def's info holds no body but its captures; its body was
        # analyzed with the enclosing one.
        bodied += [fi for fi in live if fi.body is None and fi.frame_captures is not None]
        unpublished = [f"{fi.originating_module}.{fi.name}" for fi in bodied
                       if not is_published(fi, MAY_INTERRUPT)]
        assert not unpublished, unpublished[:20]
        for fi in live:
            fi.may_interrupt_answer()
    if entry.parent == tmp_path:
        assert {fi.name for fi in bodied if fi.frame_captures is not None} >= {"plus", "noisy"}
        return
    views = [fi for fi in live if fi.root is not fi]
    assert len(bodied) > 20 and views
    if entry.parent.parent.name == "stdlib_render":
        assert {"__iter__", "native", "sqrt"} <= {fi.name for fi in live}


_NESTED_PROG = """\
from tpy import int32


def outer(n: int32) -> int32:
    def plus(x: int32) -> int32:
        return x + 1

    def noisy(x: int32) -> int32:
        print(x)
        return x
    return plus(noisy(n))


print(outer(1))
"""


def test_nested_def_publishes_may_interrupt() -> None:
    """A nested def's body is analyzed with its enclosing one, and its
    `may_interrupt` is published there: false for an inert body."""
    compiler = Compiler.from_source(_NESTED_PROG, lib_dirs=_STDLIB_DIRS)
    compiler.facts.log = FactLog()
    compiler.compile()
    got = {p.subject.name: p.value for p in compiler.facts.log.publishes
           if p.fact is MAY_INTERRUPT and p.subject.name in ("plus", "noisy")}
    assert got == {"plus": False, "noisy": True}


_BUILDER_MAC = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, types)


@builder_macro
class Maker:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        ctx.emit_record("Made", [("count", types.int32)], [])
        ctx.emit_function("made", [], types.int32, ast.quote("return 7"))
        ctx.replace_call("made", MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
"""
_BUILDER_PROG = """\
from mac import Maker


def main() -> None:
    maker = Maker()
    n = maker.end()
    print(n)


main()
"""


def test_late_born_record(tmp_path: Path) -> None:
    """The records a builder macro registers after its module's `types`
    seal are solved as one group when its expansion ends; the provider's
    input seal refuses a module solve once the seal has passed, a record is
    published once, and a record registered late outside an expansion is a
    compiler bug."""
    (tmp_path / "mac.py").write_text(_BUILDER_MAC)
    (tmp_path / "main.py").write_text(_BUILDER_PROG)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=_STDLIB_DIRS)
    compiler.facts.log = FactLog()
    compiler.compile()
    late = [p for p in compiler.facts.log.publishes
            if p.fact is NOCOPY and p.where.endswith(", late-born")]
    assert late and all(p.where.startswith("types[") for p in late)
    record = late[0].subject
    entry = next(c for c in compiler.modules.values()
                 if c.analyzer is not None and c.is_entry_point)
    ctx = entry.analyzer.ctx
    with activate_compiler(compiler):
        with pytest.raises(AssertionError):          # the input seal
            derive_record_traits([record], ctx, "types[main]")
        with pytest.raises(FactInvariantError, match="published twice"):
            derive_record_traits([record], ctx, "types[main], late-born",
                                 late=True)
        stray = next(r for r in entry.ast.records if r.name == record.name)
        with pytest.raises(FactInvariantError, match="outside a builder expansion"):
            entry.analyzer.registrar.register_record(stray)


_CYCLE = {
    "a.py": """\
from tpy import Own, Send
import b


class A(Send):
    def __init__(self, x: Own["b.B"]) -> None:
        self.x = x


def run() -> None:
    v = A(b.B(1))
    print(v.x.v)
""",
    "b.py": """\
import a


class B:
    def __init__(self, v: int) -> None:
        self.v = v


def f() -> None:
    a.run()
""",
    "main.py": "import a\na.run()\n",
}


def test_cycle_peer_default(tmp_path: Path) -> None:
    """A record trait of an import-cycle peer read before the peer's own
    `types` seal answers the fact's declared default instead of raising
    FactNotFinal (BUGS.md#import-cycle-peer-record-traits): `b.B` reads as
    not Send, so the marker claim is refused, as before the facts."""
    for name, text in _CYCLE.items():
        (tmp_path / name).write_text(text)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=_STDLIB_DIRS)
    with pytest.raises(SemanticError,
                       match="Class 'A' declares Send but field 'x: B' is not Send"):
        compiler.compile()
    peer = RecordInfo(name="P", fields=[], defining_module="b",
                      declared_nocopy=True)
    state = compiler.facts
    state.cycle_peers = frozenset({"b"})
    assert state.provisional_default(NOCOPY, peer) == (True,)
    assert state.provisional_default(SEND, peer) == (False,)
    assert state.provisional_default(MAY_INTERRUPT, peer) is None
    state.cycle_peers = frozenset()
    assert state.provisional_default(NOCOPY, peer) is None


def test_records_unsolved_reads_window_and_solve() -> None:
    """Records are unsolved inside a trait window while no solve answers:
    the fact a marker rebuild and the test-mode guard both read."""
    class Answering:
        def answers(self) -> bool:
            return True

    with F.standalone_facts():
        state = F.current_state()
        assert state is not None
        assert not F.records_unsolved()
        with F.trait_window("m"):
            assert F.records_unsolved()
            state.solves.append(Answering())
            assert not F.records_unsolved()  # a solve answering inside it
            state.solves.pop()
            assert F.records_unsolved()  # the solve over, the window open
        assert not F.records_unsolved()
