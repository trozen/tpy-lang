"""Results: the tables, and their text."""

from __future__ import annotations

from dataclasses import fields, replace
from enum import Enum
from random import Random
from typing import Any

import pytest
from counting import work
from mir_samples import SAMPLES, Sample
from one_change import Values, same_text

from tpy_mir import (
    NO_EFFECTS, BodyId, BodyPart, Counter, Holds, Keep, MirResult, MissingAnswer, Saves, Slot,
    Storage, Summary, Table, Warn, WhileWalking, to_text,
)
from tpy_mir.text.results import TABLES
from tpy_thir import (
    AnyPath, Argument, Change, ClassDecl, ClassId, Effects, Element, Failure, FixedInt, FuncId,
    FunctionDecl, Global, GlobalDecl, Literal, Local, LocalDecl, Module, NativeClass, ParamDecl,
    Path, Program, Result, Store, Unit, check,
)

UNIT = Unit()
R_NAME = Path(0, ("name",))


EXPECTED = {
    "numbers": """\
program main
  module main

module main
fn area(w: i32, h: i32) -> i32
  #3 if #2 lt(#0 read w, #1 0:i32):bool { #5 return #4 0:i32 }
  #11 return #10 add[overflow](#8 mul[overflow](#6 read w, #7 read h):i32, #9 1:i32):i32

result area
  fails check
  saves[#2] = []
  saves[#5] = []
  saves[#11] = []
  fails[#8] = [check]
  fails[#10] = [check]
""",
    "changed text": """\
program main
  module main

module main
class R copyable
  field name: str

fn R.__init__(self: &R, name: str) -> unit
  #2 (*#1 self).name = #0 read name
declare show(s: str, n: i32) -> unit

fn rename(r: &R) -> i32
  #2 (*#1 r).name = #0 "new":str
  #4 return #3 1:i32
  lines 0-2: 4, 3-4: 5

fn renamed(r: &R, old: str) -> unit
  #2 (*#1 r).name = #0 "new":str
  #6 expr #5 call show(#3 read old, #4 3:i32)
  lines 0-2: 8, 3-6: 9
declare pick(s: str, n: i32) -> bool

fn f(r: &R) -> unit
  #5 expr #4 call show(#1 read (*#0 r).name, #3 call rename(#2 read r))
  #10 expr #9 call renamed(#6 read r, #8 read (*#7 r).name)

fn g(r: &R, ready: bool) -> unit
  #7 if #6 and(#0 read ready, #5 call pick(#2 read (*#1 r).name, #4 call rename(#3 read r)))
    #11 expr #10 call show(#8 "one":str, #9 1:i32)
  else #17 if #16 call pick(#13 read (*#12 r).name, #15 call rename(#14 read r))
    #21 expr #20 call show(#18 "two":str, #19 2:i32)

result R.__init__
  replaces self.name
  reads name
  leading [#2]

result rename
  replaces r.name line 4
  saves[#2] = []
  saves[#4] = []

result renamed
  replaces r.name line 8
  anything
  reads old
  fails any
  saves[#2] = []
  saves[#6] = []

result f
  replaces r.name line 4
  replaces r.name line 8
  anything
  reads r.name
  fails any
  saves[#5] = [(#1, own)]
  saves[#10] = [(#8, own)]

result g
  replaces r.name line 4
  anything
  reads r.name
  fails any
  saves[#5] = [(#2, own)]
  saves[#6] = []
  saves[#11] = []
  saves[#16] = [(#13, own)]
  saves[#21] = []
""",
    "loops": """\
program main
  module typing
  module builtins
  module main

module builtins
class list[T] copyable[T] native
  home tpy._builtins._list
  bind cpp type "::std::vector"

module typing
protocol Iterator[T]

module builtins
native list.__init__[T](self: &readonly list[T]) -> unit
  effects known; reads self; fails any
  bind cpp template "std::vector<{T}>()"

native list.append[T](self: &list[T], owned object: T) -> unit
  effects known; reads object; reads self; resizes self; keeps self[*] <- object; fails any
  bind cpp method "push_back"

native list.__iter__[T](self: &readonly list[T]) -> Iterator[borrowed T]
  effects known; reads self; result_from self; fails any
  bind cpp function "tpy::__iter__"

module typing
declare Iterator.__next__[T](self: &Self) -> T

module main
declare use(s: str) -> unit

fn f(k: i32, t: i32) -> unit
  locals names: list[str], out: list[i32], n: str, i: i32
  #1 names = #0 call new list[str]()
  #3 out = #2 call new list[i32]()
  #5 foreach n in walk direct #4 borrow names \
by list.__iter__[str], Iterator.__next__[str] takes str
    #9 expr #8 call list.append[i32](#6 borrow out, #7 1:i32)
    #12 expr #11 call use(#10 read n)
  #16 foreach i count #13 0:i32 .. #14 read k step #15 1:i32
    #22 t = #21 add[overflow](#17 read t, #20 mul[overflow](#18 read i, #19 read i):i32):i32

result f
  anything
  output
  fails any
  fails check
  slots[names] = body 0 at #1 starts
  slots[out] = body 1 at #3 starts
  slots[n] = #5.body 0 at #5
  slots[i] = #16.body 0 at #16
  fills[#1] = names
  fills[#3] = out
  holds[#1] = empty
  holds[#3] = empty
  drops[body] = [out, names]
  storage[n] = view
  counter[#16] = same
""",
    "rebind": """\
program main
  module main

module main
class P copyable
  field n: i32
declare P.__init__(self: &P, n: i32) -> unit

fn f() -> unit
  locals q: &P, r: &P, _o1: P, _o2: P
  #2 _o1 = #1 call new P(#0 1:i32)
  #4 q = #3 borrow _o1
  #6 r = #5 read q
  #9 _o2 = #8 call new P(#7 2:i32)
  #11 q = #10 borrow _o2
  #14 (*#13 r).n = #12 5:i32

result f
  fails any
  slots[_o1] = body 0 at #2 starts
  slots[q] = body 1 at #4 starts
  slots[r] = body 2 at #6 starts
  slots[_o2] = body 3 at #9 starts
  fills[#2] = _o1
  fills[#9] = _o2
  means[#3] = _o1
  means[#10] = _o2
  means[#13] = _o1
  holds[#2] = empty
  holds[#9] = empty
  drops[body] = [_o2, _o1]
  saves[#2] = []
""",
}


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_looks_like_this(name: str) -> None:
    program, results, summaries = SAMPLES[name]
    assert check(program) == ()
    assert to_text(program, results, summaries) == EXPECTED[name]


# ------------------------------------------------------------------ tables

def test_missing_answer_names_table_and_key() -> None:
    f = MirResult()
    with pytest.raises(MissingAnswer) as e:
        f.saves[4]
    assert (e.value.table, e.value.key) == ("saves", 4)
    with pytest.raises(MissingAnswer) as e:
        f.saves.get(4)
    assert str(e.value) == "no answer in saves for 4"
    assert 4 not in f.saves


def test_nothing_is_an_answer() -> None:
    f = MirResult()
    f.saves.put(4, Saves())
    assert f.saves[4] == Saves() and 4 in f.saves


def test_answered_once() -> None:
    t: Table[int, bool] = Table("moves")
    t.put(1, True)
    with pytest.raises(ValueError, match="moves: 1 is answered twice"):
        t.put(1, True)


def test_results_of_two_functions_are_apart() -> None:
    a, b = MirResult(), MirResult()
    a.moves.put(1, True)
    assert 1 not in b.moves and a != b


# -------------------------------------------------------------------- text

Answers = tuple[Summary, MirResult]
TEXTS = ("", "integer modulo by zero", 'a "quoted", [listed] text', "line 4", " <- ",
         "za\u017c\xf3\u0142\u0107\n")


def random_result(r: Random, params: int) -> Answers:
    def some(make: Any, most: int = 3) -> tuple[Any, ...]:
        return tuple(make() for _ in range(r.randint(0, most)))

    def path() -> Path | AnyPath:
        steps = some(lambda: r.choice(("name", "line", Element(), Element(2),
                                       *(Element(Argument(k)) for k in range(params)))))
        if r.random() < 0.2:
            return AnyPath(ClassId("main", "R"), r.choice(("name", Element())))
        root = r.choice((*range(params), Global("main", None, "g"), Result()))
        return Path(root, steps)

    def line() -> int | None:
        return r.choice((None, r.randrange(100)))

    def number() -> int:
        return r.randrange(1000)

    def local() -> str:
        return r.choice(("x", "_o1", "body", "slots", "b0", "\u0928\u092e\u0938\u094d"))

    def failures() -> frozenset[Any]:
        return frozenset(some(lambda: r.choice((*Failure, *TEXTS))))

    def fill(t: Table[Any, Any], key: Any, value: Any) -> None:
        for k in dict.fromkeys(some(key)):
            t.put(k, value())

    def body() -> BodyId:
        return r.choice((BodyId(), BodyId(None, r.choice(tuple(BodyPart))),
                         BodyId(number(), r.choice(tuple(BodyPart)))))

    writes = some(lambda: (path(), r.choice(tuple(Change))))
    summary = Summary(
        Effects(r.random() < 0.5, frozenset(some(path)), frozenset(writes),
                frozenset(some(lambda: (path(), path()))), frozenset(some(path)),
                r.random() < 0.5, failures()),
        frozenset((*w, r.randrange(100)) for w in writes for _ in range(r.randrange(3))),
        frozenset(some(lambda: ("T", r.choice(("__eq__", "__del__"))))),
        frozenset(some(lambda: WhileWalking(path(), path(), line()))))
    out = MirResult(
        leading=r.choice((None, some(number))),
        warnings=some(lambda: Warn(number(), r.choice(TEXTS))))
    fill(out.slots, local, lambda: Slot(
        body(), r.randrange(9), number(), *(r.random() < 0.5 for _ in range(3))))
    fill(out.fills, number, local)
    fill(out.means, number, lambda: r.choice((None, local())))
    fill(out.holds, number, lambda: r.choice(tuple(Holds)))
    fill(out.drops, lambda: r.choice((number(), body())), lambda: some(local))
    fill(out.saves, number, lambda: Saves(some(lambda: (number(), r.choice(tuple(Keep)))),
                                          r.random() < 0.5))
    fill(out.storage, local, lambda: r.choice(tuple(Storage)))
    fill(out.counter, number, lambda: r.choice(tuple(Counter)))
    fill(out.moves, number, lambda: r.random() < 0.5)
    fill(out.fails, number, failures)
    return summary, out


def test_every_answer_is_said() -> None:
    """Another answer anywhere gives another text."""
    of = FunctionDecl(FuncId("main", None, "g"), (ParamDecl("a", UNIT), ParamDecl("b", UNIT)),
                      UNIT, None, may_interrupt=False)
    program = Program(
        (Module("main"),), (of,), (ClassDecl(ClassId("main", "R"), (), NativeClass()),), (),
        (GlobalDecl(Global("main", None, "g"), UNIT),), "main")

    def text(found: Answers) -> str:
        return to_text(program, {of.id: found[1]}, {of.id: found[0]})

    r = Random(0)
    results = [random_result(r, 2) for _ in range(200)]
    seen = {x for result in results for x in forms(result)}
    assert seen >= {(name, some) for name in TABLES for some in (True, False)}
    assert seen >= {("leading", None), ("leading", False), ("leading", True)}
    assert seen >= {*Holds, *Keep, *Storage, *Counter, *Change, *Failure}
    assert seen >= {(f.name, some) for c in (Summary, Effects) for f in fields(c)
                    for some in (True, False) if f.name != "effects"}
    values = Values(results)
    for holder, there in values.parts.items():
        if holder[0] in (Global, ClassId) or holder == (AnyPath, "owner"):
            continue  # always the same ones here; the tests of THIR change them
        changed, bad = same_text(r.sample(there, min(60, len(there))), values, r, text)
        assert changed and not bad, holder


def forms(found: Answers) -> list[object]:
    """What a random result has shown: which tables have rows, which words."""
    s, r = found
    out: list[object] = [(n, bool(getattr(r, n))) for n in TABLES]
    out.append(("leading", None if r.leading is None else bool(r.leading)))
    out += [(f.name, bool(getattr(x, f.name))) for x in (s, s.effects)
            for f in fields(x) if f.name != "effects"]
    out += [(n, getattr(slot, n)) for slot in r.slots.values()
            for n in ("starts", "static", "optional")]
    words = [*r.holds.values(), *r.storage.values(), *r.counter.values(),
             *(k for saves in r.saves.values() for _, k in saves.operands),
             *(c for _, c in s.effects.writes), *s.effects.fails]
    return out + [w for w in words if isinstance(w, Enum)]


def test_a_line_belongs_to_a_change() -> None:
    with pytest.raises(ValueError, match="not among the effects"):
        Summary(lines=frozenset({(R_NAME, Change.REPLACES, 4)}))


def test_every_table_has_a_text() -> None:
    assert list(TABLES) == [f.name for f in fields(MirResult)
                            if isinstance(getattr(MirResult(), f.name), Table)]


def test_work_grows_with_the_size() -> None:
    small, large = (work(lambda f=straight(n): to_text(*f)) for n in (100, 200))
    assert 0 < large < 2.5 * small


def straight(n: int) -> Sample:
    names = [f"x{k}" for k in range(n)]
    body = tuple(Store(Local(x), Literal(1, FixedInt(32))) for x in names)
    f = FunctionDecl(FuncId("main", None, "f"), (), Unit(), body,
                     locals=tuple(LocalDecl(x, FixedInt(32)) for x in names), may_interrupt=False)
    summary, result = Summary(replace(NO_EFFECTS, reads=frozenset(
        Path(Global("main", None, "g"), (x,)) for x in names))), MirResult()
    for k, x in enumerate(names):
        result.slots.put(x, Slot(BodyId(), k, k, starts=True))
        result.saves.put(k, Saves(((k, Keep.VALUE),)))
    held = GlobalDecl(Global("main", None, "g"), FixedInt(32))
    return (Program((Module("main"),), (f,), (), (), (held,), "main"), {f.id: result},
            {f.id: summary})


def test_answers_are_written_in_one_order() -> None:
    program = SAMPLES["numbers"][0]
    area = program.functions[0]
    ps = [Path(0, (Element(k),)) for k in range(9)]
    texts = [f"w[{k}]" for k in range(9)]
    summary, got = Summary(
        Effects(True, frozenset(ps), frozenset((p, Change.RESIZES) for p in ps),
                frozenset((p, ps[0]) for p in ps), frozenset(ps), False,
                frozenset(f"e{k}" for k in range(9))),
        frozenset(), frozenset(("T", f"m{k}") for k in range(9)),
        frozenset(WhileWalking(p, ps[0], 1) for p in ps)), MirResult()
    got.fails.put(1, frozenset(f"e{k}" for k in range(9)))
    shown = to_text(program, {area.id: got}, {area.id: summary})
    rows = shown.split("result area\n")[1].splitlines()
    fails = [f'"e{k}"' for k in range(9)]
    assert [r.strip() for r in rows] == [
        *(f"resizes {t}" for t in texts), *(f"reads {t}" for t in texts),
        *(f"keeps {t} <- w[0]" for t in texts), *(f"result_from {t}" for t in texts),
        *(f"runs T m{k}" for k in range(9)), *(f"fails {f}" for f in fails),
        *(f"walks {t} changes w[0] line 1" for t in texts), f"fails[#1] = [{', '.join(fails)}]"]
