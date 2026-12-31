"""What each place that takes ownership does with the parts it is given
(`takings`), and the two harness checks that no such place goes without its
entry (`taking_presence`)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from ..diagnostics import SemanticError
from ..facts import FactNotFinal
from ..parse import TpyExpr, TpyModule, TpyName, nodes
from ..parse.nodes import (TpyAssign, TpyNamedExpr, walk_body_stmts,
                           walk_expr_tree)
from ..testing import _compile, _entry
from ..typesys import INT32, STR, IntLiteralType, OwnType, SlotKind
from . import capture_copies
from .elem_paths import ElemPath
from .landings import Role, boundary_of, move_holder
from .taking_presence import (POSITIONS, misplaced, missing, orphans,
                              reached, uncaptured)
from .takings import Answer, PartAnswer, copies_at

if TYPE_CHECKING:
    from ..compiler import CompiledModule

HEAD = """
from tpy import Own, copy, int32, readonly

class P:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n

class H:
    a: P
    t: tuple[P, P]
    def __init__(self, a: Own[P], b: Own[P]) -> None:
        self.a = a
        self.t = (b, P(2))
"""


def _analyzed(body: str) -> CompiledModule:
    _compiler, modules = _compile(HEAD + body)
    return _entry(modules)


def _holders(entry: CompiledModule, fn: str, kind: type) -> list:
    func = next(f for f in entry.ast.functions if f.name == fn)
    found: list = []

    def expr(e: TpyExpr) -> None:
        walk_expr_tree(e, lambda x: (
            found.append(x) if isinstance(x, kind) else None) or True)

    walk_body_stmts(func.body, expr, lambda s: found.append(s)
                    if isinstance(s, kind) else None)
    return found


def _answers(entry: CompiledModule, holder: object,
             role: Role = ("value", None)) -> dict[ElemPath, Answer]:
    return {path: a.answer for path, a in
            entry.ast.takings[holder][role].answers}


def test_scalar_answers() -> None:
    entry = _analyzed("""
def f(h: H, p: P) -> None:
    q = P(3)
    r = P(4)
    h.a = P(1)
    h.a = q
    h.a = r
    h.a = copy(p)
    h.a = p
    print(r.n, p.n)
""")
    stores = _holders(entry, "f", TpyAssign)
    assert [_answers(entry, s) for s in stores] == [
        {(): a} for a in (Answer.NEW, Answer.MOVED, Answer.COPIED, Answer.NEW,
                          Answer.COPIED)]
    explicit = [entry.ast.takings[s]["value", None].answers[0][1].explicit
                for s in stores]
    assert explicit == [False, False, False, True, False]


def test_a_literal_answers_per_member() -> None:
    entry = _analyzed("""
def f(h: H, p: P) -> None:
    q = P(3)
    h.t = (q, p)
""")
    [store] = _holders(entry, "f", TpyAssign)
    assert _answers(entry, store) == {(0,): Answer.MOVED, (1,): Answer.COPIED}


def test_an_open_payload_is_hedged() -> None:
    entry = _analyzed("""
def f[T](xs: list[T], x: T) -> None:
    xs.append(x)

def main() -> None:
    xs: list[P] = []
    f(xs, P(1))
""")
    [answer] = [a for holder, roles in entry.ast.takings.items()
                for entry_ in roles.values()
                if isinstance(entry_.source, TpyName)
                and entry_.source.name == "x"
                for _path, a in entry_.answers]
    assert (answer.answer, answer.hedged) == (Answer.COPIED, True)


def test_a_walrus_and_its_sink_are_two_places() -> None:
    entry = _analyzed("""
def f(xs: list[P], p: P) -> None:
    xs.append(q := p)
    print(q.n)
""")
    [walrus] = _holders(entry, "f", TpyNamedExpr)
    sinks = [holder for holder, roles in entry.ast.takings.items()
             for taking in roles.values()
             if isinstance(taking.source, TpyNamedExpr)
             or (isinstance(taking.source, TpyName)
                 and taking.source.name == "p")]
    assert any(h is walrus for h in entry.ast.takings.keys())
    assert any(h is not walrus for h in sinks)


@pytest.mark.parametrize("read, answer", [
    ("q.n", Answer.COPIED), ("p.n", Answer.COPIED), ("1", Answer.MOVED)])
def test_a_walrus_in_a_condition_moves_where_its_names_are_dead(
        read: str, answer: Answer) -> None:
    # The lowering refuses such a head, so no test case can hold it.
    _compiler, modules = _compile(HEAD + f"""
def eat(p: Own[P]) -> bool:
    h = H(p, P(2))
    return h.a.n > 0
def f() -> None:
    p = P(1)
    if eat(q := p):
        print({read})
""")
    entry = _entry(modules)
    [call] = [c for c in _holders(entry, "f", nodes.TpyCall)
              if c.maybe_func_name == "eat"]
    assert _answers(entry, call, ("param", 0)) == {(): answer}


def _copy_words(entry: CompiledModule) -> list[str]:
    return [d.message for d in entry.analyzer.ctx.diagnostics
            if d.message.startswith("copies ")]


def test_a_walrus_member_warns_for_the_tuple_alone() -> None:
    entry = _analyzed("""
def live(ts: list[tuple[P, int32]]) -> None:
    p = P(1)
    ts.append(((q := p), 1))
    print(q.n)
def dead(ts: list[tuple[P, int32]]) -> None:
    p = P(1)
    ts.append(((q := p), 1))
""")
    for fn, binding, member in (("live", Answer.MOVED, Answer.COPIED),
                                ("dead", Answer.MOVED, Answer.MOVED)):
        [walrus] = _holders(entry, fn, TpyNamedExpr)
        [call] = [c for c in _holders(entry, fn, nodes.TpyMethodCall)
                  if c.method == "append"]
        assert _answers(entry, walrus, ("value", None)) == {(): binding}, fn
        assert _answers(entry, call, ("param", 0)) == {(0,): member}, fn
    [words] = _copy_words(entry)
    assert "tuple element 0" in words


def test_a_walrus_over_an_iterator_keeps_its_element_copies() -> None:
    # The lowering refuses the walrus, so no test case can hold it.
    entry = _analyzed("""
def f(xs: list[P], ps: list[P]) -> None:
    xs.extend(r := iter(ps))
    it = reversed(ps)
    xs.extend(s := it)
""")
    assert [w.split(";")[0] for w in _copy_words(entry)] == [
        "copies P elements"] * 2
    # The binding registered the iterator first; that it lends stays known.
    assert [entry.ast.takings[c]["param", 0].elements_lent
            for c in _holders(entry, "f", nodes.TpyMethodCall)] == [True] * 2


_NOCOPY = """
from typing import Callable, Iterable, TypedDict, Unpack
from tpy import nocopy
@nocopy
class N:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    def __call__(self) -> int32:
        return self.v
class D(TypedDict):
    v: N
def fields(**k: Unpack[D]) -> int32:
    return 1
def call(f: Callable[[], int32]) -> int32:
    return f()
def grab[I: Iterable[Own[N]]](ns: I) -> int32:
    return 1 if ns else 0
"""


@pytest.mark.parametrize("line", [
    "D(v=n)", "fields(v=n)", "fields(v=(q := n))"])
def test_a_place_refuses_a_live_object_without_a_copy(line: str) -> None:
    with pytest.raises(SemanticError, match="cannot copy non-copyable type "
                       "'N' into owned storage") as e:
        _analyzed(_NOCOPY + f"""
def f() -> None:
    n = N(1)
    {line}
    print(n.v)
""")
    assert e.value.loc is not None


_CALLABLE_OBJECTS = _NOCOPY + """
from typing import Iterator
from tpy import Fn, dispatch
class Closing:
    def __del__(self) -> None:
        pass
    def __call__(self) -> int32:
        return 1
class Holder:
    n: N
    def __init__(self) -> None:
        self.n = N(1)
    def __call__(self) -> int32:
        return self.n.v
class Copied:
    def __del__(self) -> None:
        pass
    def __copy__(self) -> Own["Copied"]:
        return Copied()
    def __call__(self) -> int32:
        return 1
class Plain[T]:
    x: T
    def __init__(self, x: Own[T]) -> None:
        self.x = x
    def __call__(self) -> int32:
        return 1
class Slot:
    f: Callable[[], int32]
    def __init__(self) -> None:
        self.f = lambda: 0
def maybe(f: Callable[[], int32] | None) -> int32:
    return 0
def run(f: Fn[[], int32]) -> int32:
    return f()
def many() -> Own[list[N]]:
    return [N(1)]
@dispatch
def either(f: Callable[[], int32]) -> int32:
    return f()
@dispatch
def either(f: N) -> int32:
    return f.v
"""


def _refused_at(body: str) -> SemanticError:
    """The error of `body`, which stands at its line marked `# here`."""
    source = _CALLABLE_OBJECTS + body
    with pytest.raises(SemanticError) as e:
        _analyzed(source)
    [line] = [i for i, text in enumerate((HEAD + source).split("\n"), 1)
              if text.endswith("# here")]
    assert e.value.loc is not None and e.value.loc.line == line
    return e.value


@pytest.mark.parametrize("obj, shown", [
    ("N(1)", "N"), ("Closing()", "Closing"), ("Holder()", "Holder"),
    ("Plain(N(1))", "Plain[N]")])
@pytest.mark.parametrize("body", [
    "    f: Callable[[], int32] = {obj}  # here",
    "    c = {obj}\n    f: Callable[[], int32] = c  # here",
    "    c = {obj}\n    f: Callable[[], int32] = c  # here\n    print(c())",
    "    f: Callable[[], int32] | None = {obj}  # here",
    "    t: tuple[Callable[[], int32], int32] = ({obj}, 1)  # here",
    "    fs: list[Callable[[], int32]] = []\n    fs.append({obj})  # here",
    "    s = Slot()\n    s.f = {obj}  # here",
    "    print(call({obj}))  # here",
    "    c = {obj}\n    print(call(c))  # here",
    "    c = {obj}\n    print(call(c), c())  # here",
    "    c = {obj}\n    print(call(q := c), c())  # here",
    "    print(maybe({obj}))  # here",
])
def test_a_callable_refuses_an_object_that_cannot_be_copied(
        body: str, obj: str, shown: str) -> None:
    e = _refused_at("\ndef f() -> None:\n" + body.format(obj=obj) + "\n")
    assert f"'{shown}' cannot be passed as Callable[[], int32] in " in str(e)
    assert (f"a Callable can only hold an object that can be copied, and "
            f"'{shown}' cannot be copied") in str(e)


@pytest.mark.parametrize("body", [
    """
def f() -> None:
    fs: list[Callable[[], int32]] = []
    for x in many():
        fs.append(x)  # here
""", """
def f() -> Callable[[], int32]:
    return N(1)  # here
""", """
def f() -> Iterator[Callable[[], int32]]:
    yield N(1)  # here
"""])
def test_a_callable_refuses_it_in_other_statements(body: str) -> None:
    assert "can only hold an object that can be copied" in str(
        _refused_at(body))


def test_a_list_literal_of_callables_refuses_it() -> None:
    # BUGS.md#literal-elem-seam-swallows-remediation: the literal words the
    # refusal itself.
    _refused_at("""
def f() -> None:
    fs: list[Callable[[], int32]] = [N(1)]  # here
""")


@pytest.mark.parametrize("line", [
    "print(run(N(1)), run(n), n.v)", "u: Callable[[], int32] | N = N(1)",
    "print(either(N(1)))", "g: Callable[[], int32] = Copied()",
    "g: Callable[[], int32] = Plain(P(1))"])
def test_an_object_no_callable_has_to_copy_is_taken(line: str) -> None:
    _analyzed(_CALLABLE_OBJECTS + f"""
def f() -> None:
    n = N(1)
    {line}
""")


def test_a_bound_takes_a_live_list_without_a_copy() -> None:
    _analyzed(_NOCOPY + """
def f() -> None:
    ns = [N(1)]
    print(grab(ns), len(ns))
""")


def test_a_dead_iterator_answers_for_the_elements_it_lends() -> None:
    entry = _analyzed("""
def f(ps: list[P]) -> None:
    it = reversed(ps)
    print(len(list(it)))
""")
    [answers] = [entry_.answers for roles in entry.ast.takings.values()
                 for entry_ in roles.values()
                 if isinstance(entry_.source, TpyName)
                 and entry_.source.name == "it"]
    assert [a.answer for _path, a in answers] == [Answer.COPIED]


def test_a_frame_holds_the_copy_of_a_lending_calls_result() -> None:
    entry = _analyzed("""
from typing import Iterator
def key(p: P) -> int32:
    return p.n
def hold(p: P) -> Iterator[int32]:
    yield p.n
def f(a: P) -> None:
    g = hold(min(a, P(2), key=key))
    h = hold(min(P(3), P(4), key=key))
    print(len(list(g)), len(list(h)))
""")
    calls = [c for c in _holders(entry, "f", nodes.TpyCall)
             if c.maybe_func_name == "hold"]
    assert [_answers(entry, c, ("param", 0)) for c in calls] == [
        {(): Answer.COPIED}, {(): Answer.NEW}]


BORROWER = """
def same(p: P) -> P:
    return p

def take(p: Own[P]) -> None:
    print(p.n)

def take_pair(t: Own[tuple[P, int32]]) -> None:
    print(t[1])

def f() -> None:
    try:
        q = P(3)
    finally:
        pass
    r = same(q)
    %s
    print(r.n)
"""


def test_a_moved_name_with_a_hidden_borrower_copies() -> None:
    # The liveness marks miss the borrow of a name first bound in a `try`:
    # the read's record says MOVE.
    entry = _analyzed(BORROWER % "take(q)")
    call = next(c for c in _holders(entry, "f", nodes.TpyCall)
                if c.func_name == "take")
    taking = entry.ast.takings[call]["param", 0]
    assert taking.borrowed == {()}
    assert taking.answers == (((), PartAnswer(Answer.COPIED,
                                              declared=False)),)


def test_a_hidden_borrower_is_asked_of_each_member() -> None:
    entry = _analyzed(BORROWER % "take_pair((q, 1))")
    call = next(c for c in _holders(entry, "f", nodes.TpyCall)
                if c.func_name == "take_pair")
    assert entry.ast.takings[call]["param", 0].borrowed == {(0,)}
    assert _answers(entry, call, ("param", 0)) == {(0,): Answer.COPIED}


def test_a_borrowing_place_shares() -> None:
    entry = _analyzed("""
def f(p: P) -> None:
    t: tuple[P, int32] = (p, 1)
    print(t[1])
""")
    [decl] = _holders(entry, "f", nodes.TpyVarDecl)
    assert _answers(entry, decl, ("init", None)) == {(0,): Answer.SHARED}


def test_an_unpack_takes_what_a_call_hands_over() -> None:
    entry = _analyzed("""
def pair() -> Own[tuple[P, int32]]:
    return (P(1), 1)

def f() -> None:
    a, b = pair()
    print(a.n, b)
""")
    [unpack] = _holders(entry, "f", nodes.TpyTupleUnpack)
    assert str(entry.ast.takings[unpack]["value", None].slot) \
        == "Own[tuple[P, int32]]"
    assert _answers(entry, unpack) == {(0,): Answer.NEW}


def test_a_part_holding_no_object_has_no_answer() -> None:
    entry = _analyzed("""
def f(h: H, p: P) -> tuple[Own[int32 | P], Own[P]]:
    t: tuple[int32, P] = (1, p)
    return t

class O:
    a: P | None
    def __init__(self) -> None:
        self.a = None
        print(self.a is None)

def g(o: O) -> None:
    o.a = None

def k(p: P) -> tuple[Own[P] | None, Own[P]]:
    return (None, p)
""")
    # An element of a name, at a slot whose union could hold an object.
    [ret] = _holders(entry, "f", nodes.TpyReturn)
    assert _answers(entry, ret) == {(1,): Answer.COPIED}
    [store] = _holders(entry, "g", TpyAssign)
    assert _answers(entry, store) == {}
    [ret] = _holders(entry, "k", nodes.TpyReturn)
    assert _answers(entry, ret) == {(1,): Answer.COPIED}


def _slots(entry: CompiledModule, kind: type) -> list[str]:
    return [str(taking.slot) for holder, roles in entry.ast.takings.items()
            if isinstance(holder, kind) for taking in roles.values()]


def test_the_slot_is_the_one_the_place_settles_to() -> None:
    entry = _analyzed("""
def f(p: P) -> None:
    xs = []
    xs.append(P(1))
    ys: list[P | int32] = [p, 1]
    ds: dict[int32, P | None] = {1: p}
    print(len(xs), len(ys), len(ds), (w := (P(2), 1))[1])

def g() -> None:
    # Settled with the enclosing body, after the nested one.
    outer = {"a": 1}
    def inner() -> None:
        alias = outer
        print(len(alias))
    inner()
""")
    assert sorted(_slots(entry, nodes.TpyVarDecl)) == [
        "dict[int32, P | None]", "dict[str, int32]", "dict[str, int32]",
        "list[P | int32]", "list[P]"]
    assert _slots(entry, nodes.TpyArrayLiteral)[0] == "Own[P | int32]"
    assert "Own[P | None]" in _slots(entry, nodes.TpyDictLiteral)
    assert _slots(entry, TpyNamedExpr) == ["tuple[P, int32]"]


def test_a_property_store_is_the_setters_place() -> None:
    entry = _analyzed("""
from tpy import auto_readonly
class B:
    _t: tuple[P, int32]
    def __init__(self) -> None:
        self._t = (P(1), 1)
    @property
    def t(self) -> tuple[auto_readonly[P], int32]:
        return self._t
    @t.setter
    def t(self, v: Own[tuple[P, int32]]) -> None:
        self._t = v

def f(b: B, p: P) -> None:
    b.t = (p, 1)
""")
    [store] = _holders(entry, "f", TpyAssign)
    assert store not in entry.ast.takings
    assert _answers(entry, store.target.property_setter_call,
                    ("param", 0)) == {(0,): Answer.COPIED}


def test_a_rebuilt_class_factory_keeps_one_lambda() -> None:
    entry = _analyzed("""
def f() -> None:
    print([len(x) for x in map(list, ["ab", "c"])])
""")
    assert len(_slots(entry, nodes.TpyLambda)) == 1


def test_a_check_after_settlement_answers_at_once() -> None:
    entry = _analyzed("""
def f(h: H, p: P) -> None:
    h.a = p
""")
    ctx, compat = entry.analyzer.ctx, entry.analyzer.compat
    [store] = _holders(entry, "f", TpyAssign)
    late = TpyAssign(store.target, store.value)
    source = nodes.TpyFieldAccess(obj=store.target.obj, field="a")
    ctx.set_expr_type(source, ctx.get_expr_type(store.target))
    ctx.func.settled = True
    # No check speaks for the copy: only the registration's record says so.
    compat.register_sink(source, entry.ast.takings[store]["value", None].slot,
                         None, declares_copies=False,
                         boundary=boundary_of(late, "value"))
    assert ctx.module_takings[late]["value", None].answers == (
        ((), PartAnswer(Answer.COPIED, declared=False)),)
    assert copies_at(ctx, source, ()) is False


def _copy_warnings(entry: CompiledModule) -> list[str]:
    return [d.message.split(";")[0] for d in entry.analyzer.ctx.diagnostics
            if d.message.startswith("copies ")]


def test_the_place_answers_for_its_source() -> None:
    entry = _analyzed("""
def f(h: H, xs: list[P], p: P, c: bool) -> None:
    q = P(3)
    h.t = (q, p)
    xs.append(w := P(4))
    xs.append(p if c else P(5))
    print(w.n)
""")
    ctx = entry.analyzer.ctx
    [literal] = _holders(entry, "f", nodes.TpyTupleLiteral)
    moved, copied = literal.elements
    assert [copies_at(ctx, literal, p) for p in ((), (0,), (1,))] \
        == [True, False, True]
    # A member asks the literal's place.
    assert copies_at(ctx, moved, ()) is False
    assert copies_at(ctx, copied, ()) is True
    # The sink around a walrus answers, not the binding of a new object.
    [walrus] = _holders(entry, "f", TpyNamedExpr)
    assert _answers(entry, walrus) == {(): Answer.NEW}
    assert copies_at(ctx, walrus, ()) is True
    [select] = _holders(entry, "f", nodes.TpyIfExpr)
    assert copies_at(ctx, select, ()) is True
    # No place takes a condition, and none a missing source.
    assert copies_at(ctx, select.condition, ()) is None
    assert copies_at(ctx, None, ()) is None


def test_a_walrus_literal_warns_once_per_copied_part() -> None:
    # The members are the binding's: new there, copied out of the name by
    # the sink around it.
    entry = _analyzed("""
def pair() -> Own[tuple[P, int32]]:
    return (P(1), 1)

def f(xs: list[tuple[P, int32]],
      ys: list[tuple[tuple[P, int32], int32]]) -> None:
    xs.append((w := (P(1), 1)))
    ys.append((v := (pair(), 1)))
    print(w[1], v[1])
""")
    assert _copy_warnings(entry) == [
        "copies P into owned storage (tuple element 0)",
        "copies P into owned storage (tuple element 0.0)"]


def test_an_owned_tuple_read_again_has_its_whole_copy_named() -> None:
    entry = _analyzed("""
def f(d: dict[str, tuple[P, int32]], t: Own[tuple[P, int32]]) -> None:
    d["a"] = t
    print(t[1])
""")
    assert _copy_warnings(entry) == [
        "copies tuple[P, int32] into container",
        "copies P into container (tuple element 0)"]


def test_reading_early_is_an_error() -> None:
    with pytest.raises(FactNotFinal):
        TpyModule([], []).takings


def test_a_module_without_bodies_publishes() -> None:
    _compiler, modules = _compile("")
    assert not list(_entry(modules).ast.takings.keys())


def test_a_trial_leaves_no_entry() -> None:
    """The first `g` tries the lambda at a `P`, whose `eat` owns it; the
    second one wins, whose `eat` borrows."""
    entry = _analyzed("""
from typing import Callable
from tpy import dispatch

class Q:
    m: int32
    def __init__(self, m: int32) -> None:
        self.m = m

@dispatch
def eat(p: Own[P]) -> str:
    return "p"

@dispatch
def eat(q: Q) -> int32:
    return q.m

@dispatch
def g[U](f: Callable[[P], U], n: str) -> int32:
    return 1

@dispatch
def g[U](f: Callable[[Q], U], n: int32) -> int32:
    return 2

def f() -> int32:
    return g(lambda x: eat(x), 1)
""")
    [lam] = _holders(entry, "f", nodes.TpyLambda)
    assert lam.body.func_name == "eat"
    assert lam.body not in entry.ast.takings


FACTORY = """
from dataclasses import dataclass, field

@dataclass
class D:
    xs: list[int32] = field(default_factory=list)
"""


def test_a_committed_default_is_a_place() -> None:
    entry = _analyzed(FACTORY)
    [landing] = [d for _o, _k, d in entry.analyzer.ctx.default_landings
                 .of_role(SlotKind.FIELD)]
    assert _answers(entry, landing.node) == {(): Answer.NEW}


def test_a_queried_default_leaves_no_entry() -> None:
    entry = _analyzed(FACTORY)
    ctx = entry.analyzer.ctx
    [landing] = [d for _o, _k, d in entry.analyzer.ctx.default_landings
                 .of_role(SlotKind.FIELD)]

    def sizes() -> list[int]:
        return [len(t) for t in (ctx.module_takings, ctx.taken_at,
                                 ctx.asked_takings) if t is not None]

    before = sizes()
    assert entry.analyzer.registrar.judge.takes(
        landing.source, OwnType(landing.slot))
    assert sizes() == before


def test_a_dict_comprehension_value_moves() -> None:
    entry = _analyzed("""
from tpy import own_iter
def make() -> Own[list[tuple[P, int32]]]:
    return [(P(1), 1)]
def f() -> None:
    d = {t[1]: t[0] for t in own_iter(make())}
    print(len(d))
""")
    [comp] = _holders(entry, "f", nodes.TpyDictComprehension)
    [role] = [r for r in entry.ast.takings[comp] if r[0] == "value_expr"]
    assert _answers(entry, comp, role) == {(): Answer.MOVED}


@pytest.mark.parametrize("element, answers", [
    ("int32", {}), ("P", {(): Answer.COPIED})])
def test_a_container_lent_to_a_dict_answers_for_its_objects(
        element: str, answers: dict[ElemPath, Answer]) -> None:
    entry = _analyzed(f"""
def f(a: dict[int32, {element}], b: dict[int32, {element}]) -> None:
    a.update(b)
""")
    [update] = _holders(entry, "f", nodes.TpyMethodCall)
    assert _answers(entry, update, ("param", 0)) == answers


@pytest.mark.parametrize("element, answers", [
    ("int32", {}), ("P", {(): Answer.MOVED})])
def test_a_list_given_to_an_owning_iterable_answers_for_its_objects(
        element: str, answers: dict[ElemPath, Answer]) -> None:
    entry = _analyzed(f"""
def f(a: list[{element}], b: Own[list[{element}]]) -> None:
    a.extend(b)
""")
    [extend] = _holders(entry, "f", nodes.TpyMethodCall)
    assert _answers(entry, extend, ("param", 0)) == answers


@pytest.mark.parametrize("count, fills, answer", [
    ("2", 2, Answer.COPIED), ("(ONE + n)", None, Answer.COPIED),
    ("TWO", 2, Answer.COPIED), ("n", None, Answer.COPIED),
    ("1", 1, Answer.NEW), ("ONE", 1, Answer.NEW),
    ("0", 0, Answer.NEW), ("-1", -1, Answer.NEW)])
def test_a_repeat_needs_an_object_per_slot(
        count: str, fills: int | None, answer: Answer) -> None:
    entry = _analyzed(f"""
from typing import Final
ONE: Final = 1
TWO: Final = 2
def f(n: int32) -> None:
    xs: list[P] = [P(1)] * {count}
""")
    [repeat] = _holders(entry, "f", nodes.TpyListRepeat)
    taking = entry.ast.takings[repeat]["elements", 0]
    assert (taking.fills, taking.several) == (
        fills, answer is Answer.COPIED)
    assert _answers(entry, repeat, ("elements", 0)) == {(): answer}


@pytest.mark.parametrize("store, lazy", [
    ("xs = [P(1)] * n", True),
    ("xs = [P(1)] * n\n    xs.append(P(2))", False),
    ("xs: list[P] = [P(1)] * n", False),
    ("xs: list[P] | None = [P(1)] * n", False),
    ("whole([P(1)] * n)", False),
    ("part([P(1)] * n)", False),
    ("each([P(1)] * n)", True),
    ("xs = [P(1)] * n\n    for x in xs:\n        print(x.n)", True),
    ("xs = [P(1)] * n\n    ys: list[P] = xs", True)])
def test_a_repeat_kept_lazy_holds_one_object(store: str, lazy: bool) -> None:
    # What decides is whether a container is built: by the list slot the repeat
    # is written at, or by what the name holding it settles as.
    entry = _analyzed(f"""
from typing import Iterable

def whole(xs: list[P]) -> int32:
    return len(xs)

def part(xs: list[P] | None) -> int32:
    return 0

def each(xs: Iterable[P]) -> int32:
    return 0

def f(n: int32) -> None:
    {store}
""")
    [repeat] = _holders(entry, "f", nodes.TpyListRepeat)
    assert entry.ast.takings[repeat]["elements", 0].fills == (
        1 if lazy else None)
    assert _answers(entry, repeat, ("elements", 0)) == {
        (): Answer.NEW if lazy else Answer.COPIED}


@pytest.mark.parametrize("store", [
    "b.ps = r", "q: list[P] = r", "q: list[P] | None = r"])
@pytest.mark.parametrize("count, use, form", [
    ("n", "each(r)", "repeat[P]"), ("2", "pair(r)", "Array[P, 2]")])
def test_a_list_slot_leaves_the_form_of_a_named_repeat(
        store: str, count: str, use: str, form: str) -> None:
    # The name's earlier use was compiled at that form.
    entry = _analyzed(f"""
from typing import Iterable
from tpy import Array

class B:
    ps: list[P]
    def __init__(self) -> None:
        self.ps = []

def pair(xs: Array[P, 2]) -> int32:
    return xs[0].n

def each(xs: Iterable[P]) -> int32:
    return 0

def f(b: B, n: int32) -> None:
    r = [P(1)] * {count}
    {use}
    {store}
""")
    [repeat] = _holders(entry, "f", nodes.TpyListRepeat)
    assert str(entry.analyzer.ctx.get_expr_type(repeat)) == form
    assert entry.ast.takings[repeat]["elements", 0].several == (count == "2")


def test_a_chain_names_each_of_its_owners() -> None:
    entry = _analyzed("""
def two(h: H, p: P) -> None:
    h.a = h.a = p

def one(h: H, p: P) -> None:
    q = h.a = p

def single(h: H, p: P) -> None:
    h.a = p
    h.a = p
""")
    def stores(fn: str) -> list[tuple[bool, bool]]:
        takings = [entry.ast.takings[s]["value", None]
                   for s in _holders(entry, fn, TpyAssign)]
        assert all(t.chain == takings[0].chain for t in takings)
        return [(t.chain is not None, t.several) for t in takings]
    assert stores("two") == [(True, True)] * 2
    assert stores("one") == [(True, False)]
    assert stores("single") == [(False, False)] * 2
    several = "each place gets its own copy of P; create a separate value " \
        "for each"
    said = [(d.loc.line, d.loc.column, d.message == several)
            for d in entry.analyzer.ctx.diagnostics]
    first = said[0][0]
    assert said == [(first, 4, True), (first, 10, True),
                    (first + 3, 8, False), (first + 6, 10, False),
                    (first + 7, 10, False)]


def test_the_whole_of_an_owned_container_is_what_a_place_takes() -> None:
    entry = _analyzed("""
def get(xs: list[Own[int32]]) -> Own[list[Own[int32]]]:
    return xs
""")
    assert ["list[Own[int32]]" in w for w in _copy_words(entry)] == [True]


def test_a_spread_lends_its_elements() -> None:
    entry = _analyzed("""
def bump(*xs: Own[P]) -> None:
    for x in xs:
        x.n = 9
def f(xs: list[P]) -> None:
    bump(*xs)
""")
    [spread] = _holders(entry, "f", nodes.TpyStarUnpack)
    [answers] = [dict(t.answers) for t in entry.ast.takings[spread].values()]
    assert {a.answer for a in answers.values()} == {Answer.SHARED}


def test_a_walrus_keeps_the_hedge_of_an_open_payload() -> None:
    # The value under it moves, but the C++ copies, and the words say so. The
    # lowering refuses the walrus, so no test case can hold it.
    entry = _analyzed("""
def f[T](xs: list[T], x: Own[T]) -> None:
    xs.append(q := x)
""")
    [append] = _holders(entry, "f", nodes.TpyMethodCall)
    [(_path, part)] = entry.ast.takings[append]["param", 0].answers
    assert part == MAY_COPY


def test_the_copy_under_a_walrus_is_the_bindings() -> None:
    entry = _analyzed("""
def f(xs: list[P], p: P) -> None:
    xs.append(q := copy(p))
""")
    [walrus] = _holders(entry, "f", TpyNamedExpr)
    [append] = _holders(entry, "f", nodes.TpyMethodCall)
    assert entry.ast.takings[walrus]["value", None].answers == (
        ((), PartAnswer(Answer.NEW, explicit=True)),)
    assert entry.ast.takings[append]["param", 0].answers == (
        ((), PartAnswer(Answer.NEW)),)


def test_a_walrus_in_a_conditional_tuple_answers_as_the_tuple() -> None:
    # The lowering refuses the select, so no test case can hold it.
    entry = _analyzed("""
def f(c: bool, ts: list[tuple[P, int32]],
      us: list[tuple[int32, tuple[P, int32]]]) -> None:
    p = P(1)
    ts.append(((q := p), 1) if c else (p, 2))
    us.append((1, ((r := p), 1) if c else (p, 2)))
    print(p.n)
""")
    ctx = entry.analyzer.ctx
    walruses = _holders(entry, "f", TpyNamedExpr)
    assert [w.target for w in walruses] == ["q", "r"]
    for walrus in walruses:
        assert copies_at(ctx, walrus, ()) is True
        assert copies_at(ctx, walrus.value, ()) is True


@pytest.mark.parametrize("body", [
    "xs.append({}(o))", "h.a = {}(o)", "h.t = ({}(o), P(1))",
    "q = P(1)\n    xs.append({}(q))", "xs.append(q := {}(o))",
    "xs.append({}(o))\n    print(o.n)", "return {}(o)", "return {}(h.a)"])
def test_the_module_spelling_of_copy_says_what_copy_says(body: str) -> None:
    def said(spelling: str) -> list[str]:
        entry = _analyzed("import tpy\n" + f"""
def f(o: Own[P], xs: list[P], h: H) -> Own[P]:
    {body.format(spelling)}
    return P(2)
""")
        return [d.message for d in entry.analyzer.ctx.diagnostics]
    assert said("tpy.copy") == said("copy")


def test_a_users_copy_over_a_star_import_is_no_copy() -> None:
    _compiler, modules = _compile(
        "from tpy import *" + HEAD.replace(" copy,", "") + """
def copy(p: P) -> P:
    return p
def f(h: H, p: P) -> None:
    h.a = copy(p)
""")
    entry = _entry(modules)
    [store] = _holders(entry, "f", TpyAssign)
    assert _answers(entry, store) == {(): Answer.COPIED}
    assert _copy_words(entry) == [
        "copies P into field; use copy() to make this explicit"]


def test_a_loop_over_pointers_never_owns_the_object() -> None:
    # The copy check of the test cases does not see the copy made of `*x`.
    entry = _analyzed("""
from typing import TypedDict
from tpy import Ptr
class D(TypedDict):
    v: P
def f(p: P) -> None:
    ps: list[Ptr[P]] = []
    ps.append(p)
    for x in ps:
        d = D(v=x)
""")
    assert _copy_words(entry) == [
        "copies P into owned storage; use copy() to make this explicit"]


def test_an_open_element_is_copied_as_its_warning_says() -> None:
    entry = _analyzed("""
def f[V](a: dict[int32, V], b: dict[int32, V]) -> None:
    a.update(b)
""")
    [update] = _holders(entry, "f", nodes.TpyMethodCall)
    [(_path, part)] = entry.ast.takings[update]["param", 0].answers
    assert part.answer is Answer.COPIED and part.hedged


def test_every_expression_field_is_classified() -> None:
    classes = {name: cls for name, cls in vars(nodes).items()
               if isinstance(cls, type) and issubclass(cls, nodes._Node)}
    expressions = {name for name, cls in classes.items()
                   if issubclass(cls, TpyExpr)}
    declared = {(name, field) for name, cls in classes.items()
                for field, ann in vars(cls).get("__annotations__", {}).items()
                if expressions.intersection(re.findall(r"\w+", ann))}
    assert declared == set(POSITIONS)


def test_a_missing_and_an_orphaned_taking() -> None:
    entry = _analyzed("""
def f(h: H, p: P) -> None:
    h.a = p
""")
    ctx, module = entry.analyzer.ctx, entry.ast
    if ctx.asked_takings is None:
        pytest.skip("the checks run under the harness flag")
    [store] = _holders(entry, "f", TpyAssign)
    tree = reached(ctx, module)
    assert not list(missing(ctx, tree)) and not orphans(ctx, tree)
    asked = ctx.asked_takings.pop(store)
    assert [(node, field) for node, field, _v in missing(ctx, tree)] == [
        (store, "value")]
    ctx.asked_takings[store] = asked
    stray = TpyAssign(TpyName("a"), TpyName("b"))
    move_holder(ctx, store, ("value", None), stray, ("value", None))
    assert orphans(ctx, tree) == [stray]


def test_a_misplaced_taking() -> None:
    entry = _analyzed("""
def f(xs: list[P], p: P) -> None:
    xs.append(p)
    ys = [p]
    print(len(ys))
""")
    ctx = entry.analyzer.ctx
    assert not list(misplaced(ctx))
    append = next(c for c in _holders(entry, "f", nodes.TpyMethodCall)
                  if c.method == "append")
    [literal] = _holders(entry, "f", nodes.TpyArrayLiteral)
    roles = ctx.module_takings[append]
    right = roles["param", 0]
    for change, reason in (
            ({"slot": OwnType(INT32)}, "is declared"),
            ({"slot": IntLiteralType(1)}, "unresolved"),
            ({"answers": ()}, "has no answer"),
            ({"source": literal.elements[0]}, " takes what "),
            ({"source": TpyName("p")}, "another argument")):
        roles["param", 0] = right._replace(**change)
        assert any(reason in w for w in misplaced(ctx)), reason
    roles["param", 0] = right


def test_the_box_of_an_any_takes_what_it_is_given() -> None:
    entry = _analyzed("""
from typing import Any
def f() -> None:
    out: list[Any] = []
    if len(u := str(3)) > 0:
        out.append(u)
    print(len(out))
""")
    ctx = entry.analyzer.ctx
    append = next(c for c in _holders(entry, "f", nodes.TpyMethodCall)
                  if c.method == "append")
    assert ctx.module_takings[append]["param", 0].slot == OwnType(STR)
    assert not list(misplaced(ctx))


def test_an_alias_read_beside_the_name_keeps_the_object_shared() -> None:
    entry = _analyzed("""
from typing import TypedDict
class D(TypedDict):
    p: P
    n: int32
def f() -> None:
    p = P(1)
    b = p
    d = D(p=p, n=b.n)
    print(d["n"])
""")
    [call] = [c for c in _holders(entry, "f", nodes.TpyCall)
              if c.maybe_func_name == "D"]
    assert _answers(entry, call, ("param", 0)) == {(): Answer.COPIED}


def test_a_local_shares_what_a_live_walrus_holds() -> None:
    entry = _analyzed("""
def f() -> None:
    p = P(1)
    q = (z := p)
    q.n = 5
    print(z.n)
""")
    [bind] = [h for h, roles in entry.ast.takings.items()
              if isinstance(h, nodes.TpyVarDecl) and h.name == "q"]
    assert _answers(entry, bind, ("init", None)) == {(): Answer.SHARED}


def _captures(entry: CompiledModule, fn: str, kind: type = nodes.TpyLambda
              ) -> list[dict[str, dict[ElemPath, PartAnswer]]]:
    """Per closure of `fn`, what it does with each part it captures."""
    return [{role[1]: dict(taking.answers)
             for role, taking in entry.ast.takings[closure].items()}
            for closure in _holders(entry, fn, kind)]


COPY, SHARE = PartAnswer(Answer.COPIED), PartAnswer(Answer.SHARED)
MOVE = PartAnswer(Answer.MOVED)
MAY_COPY = PartAnswer(Answer.COPIED, hedged=True)


def test_a_capture_shares_moves_or_copies() -> None:
    entry = _analyzed("""
from tpy import Fn
from typing import Callable
def call(f: Fn[[], int32]) -> int32:
    return f()
def keep(f: Callable[[], int32]) -> int32:
    return f()
def lent(p: P, n: int32) -> int32:
    return call(lambda: p.n + n)
def copied(p: P, n: int32, s: str) -> int32:
    return keep(lambda: p.n + n + len(s))
def cost(n: int32) -> int32:
    t = "a" * n
    return keep(lambda: len(t))
def local() -> int32:
    p = P(1)
    def g() -> int32:
        return p.n
    return g()
def moved() -> Callable[[], int32]:
    p = P(1)
    def g() -> int32:
        return p.n
    return g
def used_after() -> Callable[[], int32]:
    p = P(1)
    def g() -> int32:
        return p.n
    p.n = 2
    return g
""")
    assert _captures(entry, "lent") == [{"p": {(): SHARE}, "n": {}}]
    # A `str` parameter is a view of the caller's.
    assert _captures(entry, "copied") == [
        {"p": {(): COPY}, "n": {}, "s": {(): SHARE}}]
    assert _captures(entry, "cost") == [{"t": {(): COPY}}]
    for fn, answer in (("local", SHARE), ("moved", MOVE),
                       ("used_after", COPY)):
        assert _captures(entry, fn, nodes.TpyNestedDef) == [
            {"p": {(): answer}}], fn


def test_a_capture_at_a_last_use() -> None:
    entry = _analyzed("""
from typing import Callable
def same(p: P) -> P:
    return p
def open_form[T](x: T) -> Callable[[], Own[T]]:
    def g() -> Own[T]:
        return copy(x)
    return g
def reached() -> Callable[[], int32]:
    p = P(1)
    r = same(p)
    def g() -> int32:
        return p.n
    print(r.n)
    return g
def sibling() -> Callable[[], int32]:
    p = P(1)
    def add() -> int32:
        return p.n
    def g() -> int32:
        return add()
    return g
def main() -> None:
    open_form(P(1))
""")
    # A reference the caller still holds, until `T` says otherwise.
    assert _captures(entry, "open_form", nodes.TpyNestedDef) == [
        {"x": {(): SHARE}}]
    # Something still points into `p`: copied, as anywhere, but unwarned.
    assert _captures(entry, "reached", nodes.TpyNestedDef) == [
        {"p": {(): PartAnswer(Answer.COPIED, declared=False)}}]
    assert _captures(entry, "sibling", nodes.TpyNestedDef)[1] == {
        "add": {(): MOVE}}
    assert not [d for d in entry.analyzer.ctx.diagnostics
                if "nested function" in d.message]


def test_a_captured_tuple_answers_per_element() -> None:
    entry = _analyzed("""
from typing import Callable
def keep(f: Callable[[], int32]) -> int32:
    return f()
def mixed(t: tuple[Own[P], P]) -> int32:
    return keep(lambda: t[0].n + t[1].n)
def open_form(t: tuple[P, P]) -> int32:
    return keep(lambda: t[0].n + t[1].n)
""")
    assert _captures(entry, "mixed") == [
        {"t": {(0,): MAY_COPY, (1,): SHARE}}]
    assert _captures(entry, "open_form") == [
        {"t": {(0,): MAY_COPY, (1,): MAY_COPY}}]
    # The certainty is the printed text's.
    assert [w for w in _capture_warnings(entry) if "may keep" not in w] == []


def _capture_warnings(entry: CompiledModule) -> list[str]:
    return [d.message for d in entry.analyzer.ctx.diagnostics
            if "lambda at line" in d.message]


def test_the_capture_warning_reads_the_entry(monkeypatch) -> None:
    body = """
from typing import Callable
def keep(f: Callable[[], int32]) -> int32:
    return f()
def f(p: P) -> int32:
    return keep(lambda: p.n)
"""
    assert "copies the object 'p'" in _capture_warnings(_analyzed(body))[0]
    for answer, words in ((MAY_COPY, ["may keep its own copy of 'p'"]),
                          (SHARE, []), (MOVE, [])):
        monkeypatch.setattr(capture_copies, "_capture_answers",
                            lambda *_a, answer=answer, **_k: (((), answer),))
        said = _capture_warnings(_analyzed(body))
        assert len(said) == len(words)
        assert all(w in s for w, s in zip(words, said))


def test_a_capture_without_an_entry() -> None:
    entry = _analyzed("""
from tpy import Fn
def call(f: Fn[[], int32]) -> int32:
    return f()
def f(p: P) -> int32:
    return call(lambda: p.n)
""")
    ctx = entry.analyzer.ctx
    [lam] = _holders(entry, "f", nodes.TpyLambda)
    tree = reached(ctx, entry.ast)
    assert not list(uncaptured(ctx, tree))
    roles = ctx.module_takings[lam]
    right = roles.pop(("capture", "p"))
    assert list(uncaptured(ctx, tree)) == [(lam, "p")]
    roles["capture", "p"] = right._replace(answers=())
    assert any("has no answer" in w for w in misplaced(ctx))
    roles["capture", "p"] = right
