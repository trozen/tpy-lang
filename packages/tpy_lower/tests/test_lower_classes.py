"""Objects of plain classes: which name is the object and which refers to one, what is lent,
moved and copied, and which classes are refused."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from test_lower_program import Lower, lowered, told

from tpy_lower import MissingFact, NotSupported, Refused, sema
from tpy_lower.sema import Cls, classes
from tpy_thir import (
    Call, ClassId, ClassType, FuncId, Global, Index, Program, globals_in, to_text, walk,
)
from tpyc.parse.nodes import TpyIf, TpyModule, TpyName
from tpyc.typesys import default_read

__all__ = ["lowered"]

P = '''class P:
    n: int32
    name: str
    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name
    def bump(self, d: int32) -> int32:
        self.n += d
        return self.n
    def me(self) -> P:
        return self
    @readonly
    def twice(self) -> int32:
        return self.n * 2
    def eat(self, k: int32, o: Own[P]) -> None:
        self.n = k + o.n
def same(p: P) -> P:
    return p
def take(p: Own[P]) -> Own[P]:
    return p
def look(p: readonly[P]) -> int32:
    return p.twice()
def two(a: P, b: P) -> None:
    a.n = b.n
'''


def text(p: Program, name: str, owner: str | None = None) -> str:
    """The body of a function, its variables first, on one line."""
    [fn] = [f for f in p.functions if (f.id.owner, f.id.name) == (owner, name)]
    found = re.sub(r"#\d+ |:i32\b|:str\b|\[overflow\]", "", to_text(fn, p)).splitlines()[1:]
    return " ".join(" ".join(x for x in found if not x.startswith("  lines ")).split())


@pytest.mark.parametrize("source, thir", [
    # The name is the object where it is stored once, and what is stored is new.
    ("p = P(1, 'a')", 'locals p: P p = call new P(1, "a")'),
    ("p = take(P(1, 'a'))", 'locals p: P p = call take(call new P(1, "a"))'),
    ("p: P = P(1, 'a')", 'locals p: P p = call new P(1, "a")'),
    ("p = P(1, 'a')\nq = p\nq.n = 2",
     'locals p: P, q: &P p = call new P(1, "a") q = borrow p (*q).n = 2'),
    ("p = q = P(1, 'a')\nq.n = 2",
     'locals p: P, q: &P p = call new P(1, "a") q = borrow p (*q).n = 2'),
    # Each object has a place of its own, and the name refers to one of them.
    ("q = P(1, 'a')\nr = q\nq = P(2, 'b')\nr.n = q.n",
     'locals q: &P, r: &P, _h0: P, _h1: P '
     'q = block { _h0 = call new P(1, "a"); => borrow _h0 } r = read q '
     'q = block { _h1 = call new P(2, "b"); => borrow _h1 } (*r).n = read (*q).n'),
    ("q = a\nif c:\n    q = P(2, 'b')\nprint(q.n)",
     'locals q: &P, _h0: P q = read a '
     'if read c q = block { _h0 = call new P(2, "b"); => borrow _h0 } '
     'expr call print(read (*q).n)'),
    ("if c:\n    z = P(8, 'q')\nelse:\n    return\nprint(z.n)",
     'locals z: P if read c { z = call new P(8, "q") } else { return } expr call print(read z.n)'),
    ("for i in range(2):\n    q = P(i, 'a')\n    q.n += 1",
     'locals i: i32, q: P foreach i count 0 .. 2 step 1 q = call new P(read i, "a") '
     'q.n = add(read q.n, 1)'),
    # What a call lends is no new object, also where the object it is lent is one.
    ("d = same(P(3, 'a'))\nd.n += 1",
     'locals d: &P, _h0: P d = call same(block { _h0 = call new P(3, "a"); => borrow _h0 }) '
     '(*d).n = add(read (*d).n, 1)'),
    # A new object is lent wherever a reference is due.
    ("two(P(1, 'a'), a)",
     'locals _h0: P expr call two(block { _h0 = call new P(1, "a"); => borrow _h0 }, read a)'),
    ("print(P(1, 'a').bump(4))",
     'locals _h0: P expr call print(call P.bump(block { _h0 = call new P(1, "a"); '
     '=> borrow _h0 }, 4))'),
    ("print(take(P(1, 'a')).n)",
     'locals _h0: P expr call print(read (*block { _h0 = call take(call new P(1, "a")); '
     '=> borrow _h0 }).n)'),
    ("P(1, 'a')", 'expr call new P(1, "a")'),
    # An object of its own: moved, or copied where the name is used again.
    ("p = P(1, 'a')\ntake(p)", 'locals p: P p = call new P(1, "a") expr call take(move p)'),
    ("p = P(1, 'a')\nq = take(p)\np.n = 2\nq.n = 3",
     'locals p: P, q: P p = call new P(1, "a") q = call take(copy borrow p) p.n = 2 q.n = 3'),
    ("p = P(1, 'a')\nq = p\nq = a\ntake(q)",
     'locals p: P, q: &P p = call new P(1, "a") q = borrow p q = read a '
     'expr call take(copy read q)'),
    ("a.eat(1, P(2, 'b'))", 'expr call P.eat(read a, 1, call new P(2, "b"))'),
    ("a.eat(o=P(2, 'b'), k=1)", 'expr call P.eat(read a, 1, call new P(2, "b")) order [0, 2, 1]'),
    # Something readonly stays so by every name.
    ("q = ro\nprint(q.n)", 'locals q: &readonly P q = read ro expr call print(read (*q).n)'),
    ("q = a\nif c:\n    q = ro\nprint(q.n)",
     'locals q: &readonly P q = read a if read c { q = read ro } expr call print(read (*q).n)'),
    ("q: readonly[P] = a\nprint(q.n)",
     'locals q: &readonly P q = read a expr call print(read (*q).n)'),
    ("print(look(a) + ro.twice())",
     'expr call print(add(call look(read a), call P.twice(read ro)))'),
    # A place that a name reaches is written twice, any other is looked up once.
    ("a.n += 1", '(*a).n = add(read (*a).n, 1)'),
    ("a.name += 'x'", '(*a).name = call str.__add__(read (*a).name, "x")'),
    ("a.me().n += 1",
     'locals _h0: &P _h0 = call P.me(read a) (*_h0).n = add(read (*_h0).n, 1)'),
    ("a.me().n = 4", '(*call P.me(read a)).n = 4'),
    ("a.n = a.me().n = 3",
     'locals named __ma_0: i32 __ma_0 = 3 (*a).n = read __ma_0 '
     '(*call P.me(read a)).n = read __ma_0'),
])
def test_what_a_body_does_with_objects(lowered: Lower, source: str, thir: str) -> None:
    body = "".join(f"    {x}\n" for x in source.splitlines())
    p = lowered(f"{P}def f(a: P, ro: readonly[P], c: bool) -> None:\n{body}")
    assert text(p, "f").replace("print(i32)", "print") == thir


@pytest.mark.parametrize("source, thir", [
    # A field with an object is lent like a variable with one.
    ("q = o.p\nq.n = 2", 'locals q: &P q = borrow (*o).p (*q).n = 2'),
    ("print(o.p.n + o.sub().p.n)", 'expr call print(add(read (*o).p.n, '
     'read (*call O.sub(read o)).p.n))'),
    ("same(o.p).n = 4", '(*call same(borrow (*o).p)).n = 4'),
    # A name leads to it, so it is no other object the second time.
    ("o.p.n += 1", '(*o).p.n = add(read (*o).p.n, 1)'),
    ("o.sub().p.n += 1", 'locals _h0: &P _h0 = borrow (*call O.sub(read o)).p '
     '(*_h0).n = add(read (*_h0).n, 1)'),
    # What a field gets: a new object, one that moves, and a copy.
    ("o.p = P(1, 'a')", '(*o).p = call new P(1, "a")'),
    ("p = P(1, 'a')\no.p = p", 'locals p: P p = call new P(1, "a") (*o).p = move p'),
    ("o.p = a", '(*o).p = copy read a'),
    ("o.p = u.p", '(*o).p = copy borrow (*u).p'),
    # A part of an object that nobody has after the statement.
    ("o.p = made().p", 'locals _h0: O '
     '(*o).p = move (*block { _h0 = call made(); => borrow _h0 }).p'),
    ("take(made().p)", 'locals _h0: O '
     'expr call take(move (*block { _h0 = call made(); => borrow _h0 }).p)'),
])
def test_an_object_in_a_field(lowered: Lower, source: str, thir: str) -> None:
    body = "".join(f"    {x}\n" for x in source.splitlines())
    p = lowered(f"{P}class O:\n    p: P\n    def __init__(self) -> None:\n"
                "        self.p = P(1, 'a')\n    def sub(self) -> O:\n        return self\n"
                "def made() -> Own[O]:\n    return O()\n"
                f"def f(a: P, o: O, u: O) -> None:\n{body}")
    assert text(p, "f").replace("print(i32)", "print") == thir


@pytest.mark.parametrize("field, default", [
    ("a: int32 = 3", "3:i32"), ("a: int64 = 3", "3:i64"), ("a: float = 3", "3.0:f64"),
    ("a: int = 3", "3:int"), ("a: float32 = 0.1", "0.10000000149011612:f32"),
    ("a: bool = True", "True:bool"), ("a: str = 'x'", '"x":str'), ("a: bytes = b'x'", "b'x':bytes"),
    ("a: int32", None),
    ("a: int32 = LIMIT", "read @LIMIT"), ("a: int64 = part.LIMIT", "convert i64(read @LIMIT)"),
    ("a: int64 = int64(LIMIT)", "convert i64(read @LIMIT)"), ("a: str = NAME", "read @NAME"),
    ("a: int32 = 1 << 4", "16:i32"), ("a: float = LIMIT", "convert f64(read @LIMIT)"),
    # Its value, where the constant would have to be converted wherever it is left out, or the
    # analysis keeps no name.
    ("a: int32 = -LIMIT", "-4:i32"), ("a: int8 = LIMIT", "4:i8"), ("a: int32 = BIG", "5:i32"),
    ("a: float = BIG", "5.0:f64"), ("a: int = LIMIT", "convert int(read @LIMIT)"),
])
def test_what_a_field_starts_with(lowered: Lower, field: str, default: str | None) -> None:
    p = lowered(f"import part\nfrom part import BIG, LIMIT, NAME\nclass A:\n    {field}\nA()\n",
                real=True, part="from typing import Final\nLIMIT: Final = 4\nNAME: Final = 'nm'\n"
                "BIG: Final[int] = 5\n")
    [f] = next(c for c in p.classes if c.id.name == "A").known_fields
    assert (f.default and to_text(f.default, p)) == default


@pytest.mark.parametrize("variables, value", [
    ("n: ClassVar[int64] = 3", "3:i64"), ("n: ClassVar[float] = 1", "1.0:f64"),
    ("n: ClassVar[int] = 1 << 70", f"{1 << 70}:int"), ("n: ClassVar[bool] = False", "False:bool"),
    ("n: ClassVar = 5", "5:i32"), ("n: Final = 5", "5:i32"), ("n: Final[str] = 'a'", '"a":str'),
    # A text, whether the declaration or the analysis has a view.
    ("n: Final = 'a'", '"a":str'), ("n: Final[StrView] = 'a'", '"a":str'),
    ("k: Final = 'a'\n    n: Final = k", "read @A.k"),
    # The name of a constant means that of the class once it has one.
    ("n: ClassVar[int32] = K\n    K: Final = 3", "read @K"),
    ("K: Final = 3\n    n: ClassVar[int32] = K", "read @A.K"),
    ("K: Final = 3\n    n: ClassVar[int32] = -K", "neg[overflow](read @A.K):i32"),
    ("K: Final = 3\n    n: Final = -K", "neg[overflow](read @A.K):i32"),
    ("n: Final[float] = K", "convert f64(read @K)"),
    ("n: ClassVar[float] = -K", "convert f64(neg[overflow](read @K):i32)"),
])
def test_what_a_variable_of_a_class_starts_with(lowered: Lower, variables: str, value: str
                                                ) -> None:
    # Whoever asks for the class: its names are those of its own module.
    p = lowered("import part\ndef f(n: int32) -> None:\n    print(part.A.n)\n", real=True,
                part="from typing import ClassVar, Final\nfrom tpy import StrView, int32, int64\n"
                     f"K: Final = 9\nclass A:\n    {variables}\n")
    [n] = [g for g in p.globals if g.place.name == "n"]
    assert n.place == Global("part", "A", "n") and n.final == ("n: Final" in variables)
    assert n.value is not None and to_text(n.value, p) == value


def test_a_name_in_a_class_means_what_it_does_where_it_stands(lowered: Lower) -> None:
    # Above the class's own `K` it is the module's, in a default as in a start value.
    p = lowered("from typing import Final\nK: Final = 9\n"
                "class A:\n    a: int32 = K\n    b: Final[int32] = K + 1\n"
                "    K: Final = 3\n    c: int32 = K\n    d: Final[int32] = K + 1\n"
                "    e: int32 = int32(K)\n    def get(self) -> int32:\n        return K + A.K\n", real=True)
    fields = {f.name: f.default for c in p.classes if c.id.name == "A" for f in c.known_fields}
    starts = {**fields, **{g.place.name: g.value for g in p.globals if g.place.owner == "A"}}
    theirs, own = Global("__main__", None, "K"), Global("__main__", "A", "K")
    assert {n: g for n, v in starts.items() for g in globals_in(v)} == {
        "a": theirs, "b": theirs, "c": own, "d": own, "e": own}
    [get] = [f for f in p.functions if f.id.name == "get"]
    assert [n for n in walk(get.statements) if isinstance(n, Global)] == [theirs, own]


def test_a_name_in_a_default_that_sema_says_nothing_of_is_an_error(lowered: Lower) -> None:
    def spoil(m: TpyModule) -> None:
        named = default_read(m.records[0].fields[0].default_expr)
        assert isinstance(named, TpyName)
        named.default_referent = None
    source = "from typing import Final\nLIMIT: Final = 4\nclass A:\n    n: int32 = LIMIT\nA()\n"
    with pytest.raises(Refused) as refused:
        lowered(source, real=True, spoil=spoil)
    [(_, why)] = refused.value.problems
    assert isinstance(why, MissingFact) and "what LIMIT means" in str(why)


def test_a_start_value_without_thir_is_told_once(lowered: Lower) -> None:
    source = ("K: Final[int32] = 4\nclass A:\n    a: ClassVar[int32] = K << 2\n    n: int32\n"
              "def f(a: A) -> A:\n    A.a += 1\n    return a\nA()\n")
    assert told(lowered, "from typing import ClassVar, Final\n" + source, real=True) == [
        "__main__:6: the operator <<"]


@pytest.mark.parametrize("source, thir", [
    ("A.n = A.n + a.n", "@A.n = add(read @A.n, read @A.n)"),
    # The object is found first, and once.
    ("k = made().n", "k = block { expr call made(); => read @A.n }"),
    ("made().n = two()", "_h0 = call two() expr call made() @A.n = read _h0"),
    ("made().n += two()", "expr call made() @A.n = add(read @A.n, call two())"),
])
def test_a_variable_of_a_class(lowered: Lower, source: str, thir: str) -> None:
    p = lowered("from typing import ClassVar\nclass A:\n    n: ClassVar[int32] = 3\n"
                "def made() -> Own[A]:\n    return A()\ndef two() -> int32:\n    return 2\n"
                f"def f(a: A) -> None:\n    k = 1\n    {source}\n", real=True)
    assert text(p, "f").partition(" k = 1 ")[2] == thir


def test_a_program_has_the_variables_of_its_classes(lowered: Lower) -> None:
    p = lowered("import part\npart.A.n = 2\n", real=True, libs={
        "part": "from typing import ClassVar\nfrom tpy import int32\nclass A:\n"
                "    n: ClassVar[int32] = 3\nclass B:\n    n: ClassVar[int32] = 3\n"})
    assert [g.place for g in p.globals] == [Global("part", "A", "n")]
    assert ClassId("part", "A") in {c.id for c in p.classes}


INIT = "    def __init__(self) -> None:\n        pass\n"
OPERATORS = '''class Q:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    def __eq__(self, o: Q) -> bool:
        return self.n == o.n
    def __lt__(self, o: Q) -> bool:
        return self.n < o.n
    def __bool__(self) -> bool:
        return self.n > 0
class L:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    def __len__(self) -> int32:
        return self.n
    def __getitem__(self, k: int32) -> int32:
        return k
    def __setitem__(self, k: int64, v: int64) -> None:
        self.n = 1
class M:
    q: Q
    def __init__(self) -> None:
        self.q = Q(1)
    def __getitem__(self, k: Q) -> Q:
        return self.q
    def __setitem__(self, k: Own[Q], v: Own[Q]) -> None:
        self.q = v
class K:
    def __init__(self) -> None:
        pass
    def __getitem__(self, k: Q) -> int32:
        return k.n
    def __setitem__(self, k: Own[Q], v: int32) -> None:
        pass
class N:
    def __init__(self) -> None:
        pass
def new() -> Own[Q]:
    return Q(1)
def none() -> Own[N]:
    return N()
def at() -> int32:
    return 1
'''


@pytest.mark.parametrize("source, thir", [
    ("x = a == b", "locals x: bool x = call Q.__eq__(read a, read b)"),
    ("x = a != b", "locals x: bool x = not(call Q.__eq__(read a, read b)):bool"),
    ("x = a > b", "locals x: bool x = call Q.__lt__(read b, read a) order [1, 0]"),
    ("x = new() > new()",
     "locals x: bool, _h0: Q, _h1: Q x = call Q.__lt__(block { _h0 = call new(); => borrow _h0"
     " }, block { _h1 = call new(); => borrow _h1 }) order [1, 0]"),
    ("x = a < b < a",
     "locals x: bool x = and(call Q.__lt__(read a, read b), call Q.__lt__(read b, read a))"),
    ("x = a < new() < b",
     "locals x: bool, _h0: Q, _h1: &Q x = block { _h1 = block { _h0 = call new(); => borrow "
     "_h0 } => and(call Q.__lt__(read a, read _h1), call Q.__lt__(read _h1, read b)) }"),
    ("x = new() < a < b",
     "locals x: bool, _h0: Q x = and(call Q.__lt__(block { _h0 = call new(); => borrow _h0 }, "
     "read a), call Q.__lt__(read a, read b))"),
    ("x = new() < new() < b",
     "locals x: bool, _h0: Q, _h1: Q, _h2: &Q, _h3: &Q x = block { _h2 = block { _h0 = call "
     "new(); => borrow _h0 } _h3 = block { _h1 = call new(); => borrow _h1 } => and(call "
     "Q.__lt__(read _h2, read _h3), call Q.__lt__(read _h3, read b)) }"),
    ("w = new()\n    x = w < a < b",
     "locals w: Q, x: bool w = call new() x = and(call Q.__lt__(borrow w, read a), call "
     "Q.__lt__(read a, read b))"),
    ("w = new()\n    x = a < w < b",
     "locals w: Q, x: bool w = call new() x = and(call Q.__lt__(read a, borrow w), call "
     "Q.__lt__(borrow w, read b))"),
    ("w = new()\n    x = bool(w and a)",
     "locals w: Q, x: bool w = call new() x = and(call Q.__bool__(borrow w), call "
     "Q.__bool__(read a))"),
    ("if a:\n        pass", "if call Q.__bool__(read a) { }"),
    ("if a and not l:\n        pass",
     "if and(call Q.__bool__(read a), not(call len_truth[i32](call L.__len__(read l))):bool) {"
     " }"),
    ("x = bool(a)", "locals x: bool x = call Q.__bool__(read a)"),
    ("x = not l", "locals x: bool x = not(call len_truth[i32](call L.__len__(read l))):bool"),
    ("x = bool(new())",
     "locals x: bool, _h0: Q x = call Q.__bool__(block { _h0 = call new(); => borrow _h0 })"),
    ("x = bool(a and b)",
     "locals x: bool x = and(call Q.__bool__(read a), call Q.__bool__(read b))"),
    ("x = bool(a or b)", "locals x: bool x = or(call Q.__bool__(read a), call Q.__bool__(read b))"),
    ("x = not ((a or b) and a)",
     "locals x: bool x = not(and(or(call Q.__bool__(read a), call Q.__bool__(read b)), call "
     "Q.__bool__(read a))):bool"),
    ("x = bool(new() and a)",
     "locals x: bool, _h0: Q x = and(call Q.__bool__(block { _h0 = call new(); => borrow "
     "_h0 }), call Q.__bool__(read a))"),
    ("x = bool(c and a)", "locals x: bool x = and(read c, call Q.__bool__(read a))"),
    ("x = bool(a and c)", "locals x: bool x = and(call Q.__bool__(read a), read c)"),
    ("x = bool(a and e)", "locals x: bool x = and(call Q.__bool__(read a), True:bool)"),
    ("x = bool(e and a)", "locals x: bool x = and(True:bool, call Q.__bool__(read a))"),
    ("x = bool(e or a)", "locals x: bool x = or(True:bool, call Q.__bool__(read a))"),
    ("x = bool(e)", "locals x: bool x = True:bool"),
    ("x = bool(none())", "locals x: bool x = block { expr call none(); => True:bool }"),
    ("x = bool(c)", "locals x: bool x = read c"),
    ("x = bool(none() and a)",
     "locals x: bool x = and(block { expr call none(); => True:bool }, call Q.__bool__(read "
     "a))"),
    ("x = bool((c or a) and b)",
     "locals x: bool x = and(or(read c, call Q.__bool__(read a)), call Q.__bool__(read b))"),
    # Where the `and` is a value itself each part of it is a bool.
    ("x = i < 3 and not a",
     "locals x: bool x = and(lt(read i, 3):bool, not(call Q.__bool__(read a)):bool)"),
    ("x = not not a or c",
     "locals x: bool x = or(not(not(call Q.__bool__(read a)):bool):bool, read c)"),
    ("x = l[i]", "locals x: i32 x = call L.__getitem__(read l, read i)"),
    ("x = l[1]", "locals x: i32 x = call L.__getitem__(read l, 1)"),
    ("l[i] = i",
     "expr call L.__setitem__(read l, convert i64(read i), convert i64(read i)) order [2, 0, "
     "1]"),
    ("l[at()] = i",
     "expr call L.__setitem__(read l, convert i64(call at()), convert i64(read i)) order [2, "
     "0, 1]"),
    ("m[a] = b", "expr call M.__setitem__(read m, copy read a, copy read b) order [2, 0, 1]"),
    ("m[new()] = new()", "expr call M.__setitem__(read m, call new(), call new()) order [2, 0, 1]"),
    ("l[i] += i",
     "expr call L.__setitem__(read l, convert i64(read i), convert i64(add(call "
     "L.__getitem__(read l, read i), read i))) order [0, 2, 1]"),
    ("l[1] += 1",
     "expr call L.__setitem__(read l, 1:i64, convert i64(add(call L.__getitem__(read l, 1), "
     "1))) order [0, 2, 1]"),
    ("l[at()] += 1",
     "locals _h0: i32 _h0 = call at() expr call L.__setitem__(read l, convert i64(read _h0), "
     "convert i64(add(call L.__getitem__(read l, read _h0), 1))) order [0, 2, 1]"),
    ("m[a].n = 1", "(*call M.__getitem__(&Q)(read m, read a)).n = 1"),
    ("x = m[a].n", "locals x: i32 x = read (*call M.__getitem__(&Q)(read m, read a)).n"),
    ("x = ro[a].n", "locals x: i32 x = read (*call M.__getitem__(&readonly Q)(read ro, read a)).n"),
    ("h[new()] += 1",
     "locals _h0: Q, _h1: &Q _h1 = block { _h0 = call new(); => borrow _h0 } expr call "
     "K.__setitem__(read h, move *_h1, add(call K.__getitem__(read h, read _h1), 1)) order [0,"
     " 2, 1]"),
    ("h[a] += 1",
     "expr call K.__setitem__(read h, copy read a, add(call K.__getitem__(read h, read a), 1))"
     " order [0, 2, 1]"),
])
def test_an_operator_on_an_object_is_a_call(lowered: Lower, source: str, thir: str) -> None:
    p = lowered(OPERATORS + "def f(a: Q, b: Q, l: L, m: M, e: N, ro: readonly[M], c: bool, "
                f"i: int32, h: K) -> None:\n    {source}\n")
    assert text(p, "f") == thir


def test_a_method_of_an_operator_with_more_parameters(lowered: Lower) -> None:
    p = lowered("class D:\n" + INIT + "    def __len__(self, k: int32 = 2) -> int32:\n"
                "        return k\n    def __setitem__(self, i: int32, v: int32, by: int32 = 3)"
                " -> None:\n        pass\ndef f(d: D) -> None:\n    if d:\n        d[1] = 4\n")
    assert text(p, "f") == (
        "if call len_truth[i32](call D.__len__(read d, 2)) expr call D.__setitem__(read d, 1, "
        "4, 3) order [2, 0, 1, 3]")


def test_the_two_methods_that_read_an_element(lowered: Lower) -> None:
    p = lowered(OPERATORS + "def f(m: M, ro: readonly[M], q: Q) -> None:\n"
                "    m[q].n = 1\n    x = ro[q].n\n")
    read, look = (f for f in p.functions if (f.id.owner, f.id.name) == ("M", "__getitem__"))
    assert [("readonly" in str(to_text(f, p).splitlines()[0])) for f in (read, look)] == [
        False, True]
    called = [n.target.func for f in p.functions if f.id.name == "f" for n in walk(f.statements)
              if isinstance(n, Call)]
    assert called == [read.id, look.id]


@pytest.mark.parametrize("value, word", [
    ("a and b", "and"), ("a or new()", "or"), ("(a or b) and a", "or"), ("a and True", "and"),
    ("i < 3 or a", "or"), ("i < 3 and (c or a)", "or"), ("e and c", "and")])
def test_one_of_two_objects_is_no_value_yet(lowered: Lower, value: str, word: str) -> None:
    source = OPERATORS + f"def f(a: Q, b: Q, c: bool, e: N, i: int32) -> None:\n    x = {value}\n"
    assert [x.partition(": ")[2] for x in told(lowered, source)] == [
        f"an `{word}` that gives an object"]


@pytest.mark.parametrize("use", [
    "x = a < b", "x = a > b", "x = a != b", "x = a < b < a", "x = not a < b", "x = c and a < b",
    "if a < b:\n        pass", "if b < a < b:\n        pass", "return a < b"])
def test_a_comparison_that_gives_no_bool(lowered: Lower, use: str) -> None:
    source = ("class I:\n" + INIT + "    def __lt__(self, o: I) -> int32:\n        return 1\n"
              "    def __eq__(self, o: I) -> int32:\n        return 1\n"
              f"def f(a: I, b: I, c: bool) -> bool:\n    {use}\n")
    if "return" not in use:
        source += "    return True\n"
    assert set(told(lowered, source)) == {"__main__:11: the truth of anything but a bool"}


def test_a_large_condition_has_each_operand_once(lowered: Lower) -> None:
    value = " and ".join(["(a or b)"] * 8)
    p = lowered(OPERATORS + "def f(a: Q, b: Q) -> None:\n"
                f"    x = bool({value})\n    y = not ({value})\n")
    assert text(p, "f").count("Q.__bool__") == 2 * 16


def test_without_a_truth_test_nothing_is_guessed(lowered: Lower) -> None:
    def spoil(m: TpyModule) -> None:
        [f] = [f for f in m.functions if f.name == "f"]
        assert isinstance(f.body[0], TpyIf) and f.body[0].condition.truth_test is not None
        f.body[0].condition.truth_test = None

    source = OPERATORS + "def f(e: N) -> None:\n    if e:\n        pass\n"
    lowered(source)
    with pytest.raises(Refused, match="truth test of an object"):
        lowered(source, spoil=spoil)


def test_a_constructor_that_the_class_does_not_declare(lowered: Lower) -> None:
    p = lowered(P + "class Noisy:\n    def __init__(self, n: int32 = -2, s: str = 'a') -> None:\n"
                "        print(n)\nclass Bare:\n    n: int32 = 3\nclass H:\n    b: Bare\n"
                "    k: int32\n    z: Noisy\nclass Not:\n    p: P\nclass Nobody:\n    b: Bare\n"
                "def f() -> None:\n    h = H()\n    h.b = Bare()\n    H()\n")
    assert text(p, "f") == (
        "locals h: H h = call new H() h.b = call new Bare() expr call new H()")
    assert text(p, "__init__", "H") == (
        '(*self).b = call new Bare() (*self).z = call new Noisy(-2, "a")')
    made = {f.id.owner: f for f in p.functions if f.id.name == "__init__" and f.id.owner}
    # Every class of the module has one, but not where an object in it needs an argument.
    assert made.keys() == {"P", "Noisy", "Bare", "H", "Nobody"}
    assert made["Bare"].body == ()
    # Each statement stands where its field does.
    line = P.count("\n") + 9
    assert set(made["H"].lines.values()) == {line, line + 2}


def test_a_made_constructor_of_a_library_module(lowered: Lower) -> None:
    p = lowered("import part\nfrom part import A\ndef f() -> None:\n    A()\n    part.B()\n",
                libs={"part": "class A:\n    n: int32\nclass B:\n    a: A\nclass C:\n    a: A\n"})
    assert [f.id.owner for f in p.functions if f.id.name == "__init__"][1:] == ["A", "B"]


def test_a_made_constructor_gives_the_defaults(lowered: Lower) -> None:
    source = ("from part import LIMIT\nclass P:\n    def __init__(self, n: int32 = LIMIT) -> None:\n"
              "        pass\nclass H:\n    n: int32\n    p: P\n")
    p = lowered(source, part="from typing import Final\nLIMIT: Final = 4\n")
    assert "call new P(read @LIMIT)" in text(p, "__init__", "H")


def test_a_class_is_looked_at_once(lowered: Lower, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    real = classes._refused_itself

    def counted(c: Cls) -> Iterator[NotSupported]:
        asked.append(c.info.name)
        return real(c)

    monkeypatch.setattr(classes, "_refused_itself", counted)
    lowered("".join(f"class C{k}:\n    p: C{k - 1}\n" for k in range(20, 0, -1))
            + "class C0:\n    n: int32\nclass Two:\n    a: C9\n    b: C9\n"
            "def f(c: C20) -> None:\n    d = C20()\n")
    assert sorted(asked) == sorted([*(f"C{k}" for k in range(21)), "Two"])


def test_a_constructor_of_the_program_is_refused_once(lowered: Lower) -> None:
    source = "class A:\n    def __init__(self, a: list[int32]) -> None:\n        pass\n"
    # On the minimal library, without `list`, the constructor has no declaration at all.
    assert told(lowered, source, real=True) == ["__main__:4: the type list[int32]"]


def test_a_variable_of_a_class_that_the_output_has(lowered: Lower) -> None:
    source = ("from typing import Final\nfrom tpy.extern import native\n@native\nclass A:\n"
              "    FLAG: Final[int32]\ndef f() -> int32:\n    return A.FLAG\n")
    assert "__main__:7: a variable of a class with @native" in told(lowered, source)


def test_methods_and_results(lowered: Lower) -> None:
    p = lowered(P)
    assert text(p, "__init__", "P") == "(*self).n = read n (*self).name = read name"
    assert text(p, "bump", "P") == (
        "(*self).n = add(read (*self).n, read d) return read (*self).n")
    assert text(p, "me", "P") == "return read self"
    assert text(p, "same") == "return read p"
    assert text(p, "take") == "return move p"
    found = {f.id: f for f in p.functions}
    of = {n: found[FuncId("__main__", "P", n)].params[0].type for n in ("bump", "twice")}
    assert [t.readonly for t in of.values()] == [False, True]  # type: ignore[attr-defined]


def test_a_variable_of_a_module_is_a_reference(lowered: Lower) -> None:
    p = lowered(P + "p = P(1, 'a')\nq = p\nq.n = 2\ndef f() -> None:\n    p.n += 1\n")
    assert {g.place.name: str(g.type).count("Ref") for g in p.globals} == {"p": 1, "q": 1}
    assert text(p, "__init__") == (
        'locals _h0: P @p = block { _h0 = call new P(1, "a"); => borrow _h0 } '
        '@q = read @p (*@q).n = 2')
    assert text(p, "f") == "(*@p).n = add(read (*@p).n, 1)"


def test_every_method_of_a_module_of_the_user_is_there(lowered: Lower) -> None:
    """Of a class of the library those that are called."""
    p = lowered("from part import S\nclass A:\n    def __init__(self) -> None:\n        pass\n"
                "    def g(self) -> None:\n        pass\ndef f(s: S) -> None:\n    s.used()\n",
                libs={"part": "class S:\n    n: int32\n    def __init__(self) -> None:\n"
                              "        self.n = 1\n    def used(self) -> None:\n        self.n = 2\n"
                              "    def unused(self) -> None:\n        pass\nclass Unused:\n    pass\n"})
    assert {(f.id.owner, f.id.name) for f in p.functions if f.id.owner} == {
        ("A", "__init__"), ("A", "g"), ("S", "used")}
    assert {c.id for c in p.classes if c.id.module in ("__main__", "part")} == {
        ClassId("__main__", "A"), ClassId("part", "S")}


@pytest.mark.parametrize("source, at", [
    ("p = P(1, 'a')\n", 0), ("take(p)\n", 1), ("return p\n", 2), ("p.eat(1, p)\n", 1)])
def test_without_the_answer_of_the_analysis_nothing_is_guessed(lowered: Lower, source: str,
                                                               at: int) -> None:
    def spoil(m: TpyModule) -> None:
        lines = {*range(FIRST, FIRST + 3)}
        for holder in list(m.takings.keys()):
            if holder.loc is not None and holder.loc.line in lines:
                del m.takings[holder]

    FIRST = P.count("\n") + 4
    head = "def f(p: Own[P]) -> Own[P]:\n    q = P(1, 'a')\n    "
    end = "" if source.startswith("return") else "    return P(1, 'b')\n"
    source = P + head.replace("q = P(1, 'a')", "pass") + source.replace("p = P", "q = P") + end
    lowered(source)
    with pytest.raises(Refused) as refused:
        lowered(source, spoil=spoil)
    [(_, why)] = refused.value.problems
    assert isinstance(why, MissingFact)


@pytest.mark.parametrize("source, line, what", [
    ("class B:\n" + INIT + "class A(B):\n" + INIT, 4, "a class with a base class"),
    ("from typing import ClassVar\nclass A:\n    n: ClassVar[tuple[int32, bool]] = (3, True)\n"
     + INIT, 3, "a variable of a class of the type tuple[int32, bool]"),
    ("class A:\n    p: P\n    def __init__(self) -> None:\n        self.p = P()\n"
     "class P:\n    n: list[int32]\n    def __init__(self) -> None:\n        self.n = [1]\n",
     2, "a field of the type P"),
    # What it is about stands further inside.
    ("class A:\n    p: P\n    def __init__(self) -> None:\n        self.p = P()\n"
     "class P:\n    q: Q\n    def __init__(self) -> None:\n        self.q = Q()\n"
     "class Q(ValueType):\n" + INIT, 2, "a field of the type P"),
    ("class P:\n" + INIT + "class A:\n    p: readonly[P]\n    def __init__(self) -> None:\n"
     "        self.p = P()\n", 5, "a field of the type readonly[P]"),
    ("class A:\n    p: list[int32]\n    def __init__(self) -> None:\n        self.p = [1]\n", 2,
     "a field of the type list[int32]"),
    ("class A:\n" + INIT + "    @property\n    def p(self) -> int32:\n        return 1\n", 5,
     "a property"),
    ("class A:\n" + INIT + "    @staticmethod\n    def p() -> int32:\n        return 1\n", 5,
     "a static method"),
    ("class A:\n" + INIT + "    @classmethod\n    def p(cls) -> int32:\n        return 1\n", 5,
     "a classmethod"),
    ("class A:\n" + INIT + "    def __contains__(self, o: A) -> bool:\n        return True\n", 4,
     "the method __contains__"),
    ("class A:\n" + INIT + "    def __copy__(self) -> Own[A]:\n        return A()\n", 4,
     "the method __copy__"),
    ("class A:\n" + INIT + "    @dispatch\n    def g(self, n: int32) -> int32:\n"
     "        return 1\n    @dispatch\n    def g(self, n: bool) -> int32:\n        return 2\n", 5,
     "several methods of one name"),
    # Only what one method with `@auto_readonly` stands for is two methods.
    ("class A:\n" + INIT + "    @dispatch\n    def __getitem__(self, n: int32) -> int32:\n"
     "        return 1\n    @dispatch\n    def __getitem__(self, n: bool) -> int32:\n"
     "        return 2\n", 5, "several methods of one name"),
    ("class A:\n" + INIT + "    @hotpath\n    def g(self) -> int32:\n        return 1\n", 5,
     "@hotpath"),
    ("class A[T]:\n    def __init__(self, x: T) -> None:\n        pass\n", 1, "a generic class"),
    ("class A:\n    class B:\n        def __init__(self) -> None:\n            pass\n" + INIT, 2,
     "a class inside another one"),
    ("class A(ValueType):\n" + INIT, 1, "a class whose objects are values"),
    ("class A:\n" + INIT + "    def g(self: Own[Self]) -> None:\n        pass\n", 4,
     "a method that takes its object over"),
    ("class A:\n" + INIT + "    @native\n    def g(self) -> int32:\n        return 1\n", 5, "a method with @native"),
    ("class A:\n" + INIT + "    def g[T](self, x: T) -> T:\n        return x\n", 4, "a generic function"),
    ("class A(Enum):\n    X = 1\n    def g(self) -> int32:\n        return 1\n", 1, "an enum"),
    ("class A:\n" + INIT + "A = 3\n", 4, "A, a class and a variable,"),
])
def test_a_class_that_is_not_plain(lowered: Lower, source: str, line: int, what: str) -> None:
    head = ("from enum import Enum\nfrom typing import Self\n"
            "from tpy import Own, ValueType, hotpath, nocopy\n"
            "from tpy.extern import native\n")
    # The program has two lines before its own.
    assert f"__main__:{line + 6}: {what}" in told(lowered, head + source, real=True)


ENDS = """class A:
    def __init__(self) -> None:
        pass
    def __del__(self) -> None:
        BODY
@nocopy
class B:
    a: A
    def __init__(self) -> None:
        self.a = A()
def wait(n: int32) -> None:
    while n > 0:
        n -= 1
"""


@pytest.mark.parametrize("body, yes", [("pass", False), ("wait(3)", True)])
def test_what_runs_where_an_object_ends(lowered: Lower, body: str, yes: bool) -> None:
    head = "from tpy import nocopy\n"
    p = lowered(head + ENDS.replace("BODY", body))
    [end] = [fn for fn in p.functions if fn.id.name == "__del__"]
    assert end.may_interrupt is yes
    a, b = (next(c for c in p.classes if c.id.name == n) for n in "AB")
    assert a.copyable is b.copyable is None
    assert [Index(p).run_at_end(ClassType(c.id)) for c in (a, b)] == [(end.id,)] * 2


def test_what_an_end_of_a_library_runs_comes_with_its_class(lowered: Lower) -> None:
    """No call names the `__del__`, and of a library only what is used is in the program."""
    noisy = """def say(n: int32) -> None:
    pass
def unused() -> None:
    pass
class Noisy:
    n: int32
    def __init__(self) -> None:
        self.n = 1
    def __del__(self) -> None:
        say(self.n)
"""
    p = lowered("from noisy import Noisy\ndef f() -> None:\n    a = Noisy()\n", libs={"noisy": noisy})
    there = {(f.id.owner, f.id.name) for f in p.functions
             if f.id.module == "noisy" and f.body is not None}
    assert there == {("Noisy", "__init__"), ("Noisy", "__del__"), (None, "say")}


ENDED = """class Noisy:
    n: int32
    def __init__(self) -> None:
        self.n = 1
    def __del__(self) -> None:
        pass
"""


def test_a_class_of_a_library_is_not_taken_without_its_end(
        lowered: Lower, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its objects would end without a word."""
    asked = sema.may_interrupt

    def spoiled(f: sema.Func) -> bool:
        if f.info.name == "__del__":
            raise MissingFact(None, "answer about this end", "a test")
        return asked(f)

    source = "from noisy import Noisy\ndef f() -> None:\n    a = Noisy()\n"
    lowered(source, libs={"noisy": ENDED})
    monkeypatch.setattr(sema, "may_interrupt", spoiled)
    with pytest.raises(Refused) as refused:
        lowered(source, libs={"noisy": ENDED})
    [(module, why)] = refused.value.problems
    assert module == "noisy" and isinstance(why, MissingFact)
    assert why.fact == "answer about this end"
    # Where the `__del__` stands.
    assert why.line == 7


PAIR = """class C:
    p: P
    def __init__(self) -> None:
        self.p = P(1, 'a')
    @auto_readonly
    def part(self) -> P:
        return self.p
    def __getitem__(self, k: int32) -> P:
        return self.p
"""


def test_a_name_that_is_readonly_later_calls_the_method_for_a_readonly_object(
        lowered: Lower) -> None:
    source = P + PAIR + "def f(a: readonly[C]) -> None:\n    s = C()\n    s{}.n\n"
    for read, name in (("[0]", "__getitem__"), (".part()", "part")):
        p, q = (lowered(source.format(read) + end) for end in ("", "    s = a\n"))
        both = [f.id for f in p.functions if f.id.name == name]
        [may, readonly] = [next(n.target.func for f in x.functions if f.id.name == "f"
                                for n in walk(f.statements)
                                if isinstance(n, Call) and n.target.func.name == name)
                           for x in (p, q)]
        assert {may, readonly} == set(both) and may != readonly
        by_id = {f.id: f for f in p.functions}
        assert [by_id[i].params[0].type.readonly for i in (may, readonly)] == [False, True]


def test_a_method_that_a_macro_writes_is_refused_at_its_class(lowered: Lower) -> None:
    macro = ("__tpy__ = {'mod': 'macro'}\nfrom tpyc.macro_api import ClassInfo, class_macro\n"
             "@class_macro\ndef adds(cls: ClassInfo) -> None:\n"
             "    cls.add_method_from_source('def extra(self) -> int32:\\n    return 1\\n')\n")
    assert told(lowered, "from cm import adds\n@adds\nclass A:\n" + INIT + "A().extra()\n",
                cm=macro) == ["__main__:5: a method that a macro gives as source text"]


def test_a_field_that_a_macro_gives_a_factory_is_refused_at_its_line(lowered: Lower) -> None:
    # `field(default_factory=P)` of a dataclass is one, whose `__repr__` is refused before it.
    macro = ("__tpy__ = {'mod': 'macro'}\nfrom tpyc.macro_api import ClassInfo, ast, class_macro\n"
             "@class_macro\ndef makes(cls: ClassInfo) -> None:\n"
             "    cls.fields[0].set_default(ast.call('B'), is_factory=True)\n")
    source = ("class B:\n    n: int32 = 1\n@makes\nclass A:\n    b: B\n"
              "    def __init__(self) -> None:\n        self.b = B()\nA()\n")
    assert told(lowered, "from cm import makes\n" + source, cm=macro) == [
        "__main__:8: a default of a field that is no constant"]


@pytest.mark.parametrize("body, what", [
    ("q = a if c else b", "`a if c else b`"),
    ("x = a is b", "the operator is"),
    ("x = a is not b", "the operator is not"),
    ("q = a or P()", "an `or` that gives an object"),
    ("q = a and P()", "an `and` that gives an object"),
    ("x = a == b", "a comparison of P and P"),
    ("q = P()\n    del q", "a `del`"),
    ("a.__init__()", "a call of __init__"),
    ("own = P()", "an assignment to the parameter own, which owns its object,"),
    ("q = copy(a)", "a call of copy"),
    ("g(a)", "a function with @native that takes or gives an object"),
    ("x = part.K", "the name part as a value"),
    ("q = R()", "the type R (a class with a base class)"),
])
def test_what_nobody_does_with_an_object_yet(lowered: Lower, body: str, what: str) -> None:
    source = ("import part\nfrom tpy import Own, copy\nfrom tpy.extern import native\n"
              "class P:\n" + INIT + "class R(P):\n    pass\n@native\ndef g(p: P) -> None: ...\n"
              f"def f(a: P, b: P, own: Own[P], c: bool) -> None:\n    {body}\n")
    part = "K: int32\nclass S:\n    def __init__(self, n: int32) -> None:\n        pass\n"
    errors = told(lowered, source, real=True, part=part)
    line = 14 + body.count("\n") * ("del" in body)
    assert f"__main__:{line}: {what}" in errors, errors


@pytest.mark.parametrize("body, line", [
    ("P(1)", 1),
    ("p = P(1)", 1),
    ("p = P(1)\np = P(2)", 2),
    ("if c:\n    p = P(1)\nelse:\n    return", 2),
    ("while c:\n    p = P(1)", 2),
    ("look(P(1))", 1),
    ("x = P(1).n", 1),
    ("E()", 1),
])
def test_an_object_that_cannot_be_moved(lowered: Lower, body: str, line: int) -> None:
    """Refused where it is made, wherever that is: it may be given a place it has to be moved to."""
    source = ("from tpy import nomove\nMARK\nclass P:\n    n: int32\n"
              "    def __init__(self, n: int32) -> None:\n        self.n = n\n"
              "MARK\nclass E:\n    n: int32\ndef look(p: P) -> None:\n    pass\n"
              "def f(c: bool) -> None:\n" + "".join(f"    {x}\n" for x in body.splitlines()))
    lowered(source.replace("MARK", ""), real=True)
    # The program has two lines before its own.
    assert (f"__main__:{14 + line}: an object of {body[0] if body[0] == 'E' else 'P'}, which "
            "cannot be moved,"
            in told(lowered, source.replace("MARK", "@nomove"), real=True))


@pytest.mark.parametrize("real", [True, False])
def test_every_use_of_a_class_tells_what_is_wrong_with_it(lowered: Lower, real: bool) -> None:
    # The minimal library does not have the type of the field, so the class has no declaration.
    source = ("from tpy import Own\nclass A:\n    x: list[int32]\n    def __init__(self) -> None:\n"
              "        self.x = []\n    def f(self) -> int32:\n        return 1\n"
              "def g(a: A) -> int32:\n    return a.f()\ndef h(a: Own[A]) -> Own[A]:\n    return a\n"
              "print(g(A()))\nb = A()\n")
    use = "the type A (a field of the type list[int32])"
    # The program has two lines before its own. Each line has one error.
    assert told(lowered, source, real=real) == [
        "__main__:5: a field of the type list[int32]",
        *(f"__main__:{k}: {use}" for k in (10, 12, 14, 15))]


def test_self_is_never_another_object(lowered: Lower) -> None:
    assert told(lowered, P + "class A:\n" + INIT + "    def g(self) -> None:\n        self = A()\n"
                ) == [f"__main__:{P.count(chr(10)) + 7}: an assignment to self"]


def test_what_a_protocol_alone_asks_for_is_no_object(lowered: Lower) -> None:
    part = ("from typing import Protocol\nfrom tpy.extern import native\n"
            "class Two(Protocol):\n    @readonly\n    def twice(self) -> int32: ...\n"
            "@native\ndef g(x: readonly[Two]) -> None: ...\n")
    assert told(lowered, P + "from part import g\ng(P(1, 'a'))\n", real=True, libs={"part": part}) == [
        f"__main__:{P.count(chr(10)) + 4}: an object as this argument"]
