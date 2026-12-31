"""Objects of plain classes: which name is the object and which refers to one, what is lent,
moved and copied, and which classes are refused."""

from __future__ import annotations

import re
import pytest
from test_lower_program import Lower, lowered, told

from tpy_lower import MissingFact, Refused
from tpy_thir import ClassId, FuncId, Program, to_text
from tpyc.parse.nodes import TpyModule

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


def test_every_method_of_the_own_module_is_there(lowered: Lower) -> None:
    """Of a class of another module those that are called."""
    p = lowered("from part import S\nclass A:\n    def __init__(self) -> None:\n        pass\n"
                "    def g(self) -> None:\n        pass\ndef f(s: S) -> None:\n    s.used()\n",
                part="class S:\n    n: int32\n    def __init__(self) -> None:\n        self.n = 1\n"
                     "    def used(self) -> None:\n        self.n = 2\n"
                     "    def unused(self) -> None:\n        pass\nclass Unused:\n    pass\n")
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


INIT = "    def __init__(self) -> None:\n        pass\n"


@pytest.mark.parametrize("source, line, what", [
    ("class B:\n" + INIT + "class A(B):\n" + INIT, 4, "a class with a base class"),
    ("class A:\n    pass\n", 1, "a class without __init__"),
    ("class A:\n    n: int32 = 3\n" + INIT, 2, "a default of a field"),
    ("from typing import ClassVar\nclass A:\n    n: ClassVar[int32] = 3\n" + INIT, 3,
     "a variable of a class"),
    ("class A:\n    p: P\n    def __init__(self) -> None:\n        self.p = P()\n"
     "class P:\n" + INIT, 2, "a field of the type P"),
    ("class A:\n    p: list[int32]\n    def __init__(self) -> None:\n        self.p = [1]\n", 2,
     "a field of the type list[int32]"),
    ("class A:\n" + INIT + "    @property\n    def p(self) -> int32:\n        return 1\n", 5,
     "a property"),
    ("class A:\n" + INIT + "    @staticmethod\n    def p() -> int32:\n        return 1\n", 5,
     "a static method"),
    ("class A:\n" + INIT + "    @classmethod\n    def p(cls) -> int32:\n        return 1\n", 5,
     "a classmethod"),
    ("class A:\n" + INIT + "    def __eq__(self, o: A) -> bool:\n        return True\n", 4,
     "the method __eq__"),
    ("class A:\n" + INIT + "    def __del__(self) -> None:\n        pass\n", 4,
     "the method __del__"),
    ("@nocopy\nclass A:\n" + INIT, 2, "@nocopy"),
    ("class A:\n" + INIT + "    @dispatch\n    def g(self, n: int32) -> int32:\n"
     "        return 1\n    @dispatch\n    def g(self, n: bool) -> int32:\n        return 2\n", 5,
     "several methods of one name"),
    ("class A:\n" + INIT + "    @auto_readonly\n    def g(self) -> A:\n        return self\n", 5,
     "several methods of one name"),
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
            "from tpy import Own, ValueType, auto_readonly, nocopy\n"
            "from tpy.extern import native\n")
    # The program has two lines before its own.
    assert f"__main__:{line + 6}: {what}" in told(lowered, head + source, real=True)


@pytest.mark.parametrize("body, what", [
    ("q = a if c else b", "`a if c else b`"),
    ("x = a is b", "the operator is"),
    ("x = a is not b", "the operator is not"),
    ("x = not a", "the truth of anything but a bool"),
    ("q = a or P()", "the truth of anything but a bool"),
    ("q = a and P()", "the truth of anything but a bool"),
    ("x = a == b", "a comparison of P and P"),
    ("if a:\n        pass", "the truth of anything but a bool"),
    ("q = P()\n    del q", "a `del`"),
    ("a.__init__()", "a call of __init__"),
    ("own = P()", "an assignment to the parameter own, which owns its object,"),
    ("q = copy(a)", "a call of copy"),
    ("g(a)", "a function with @native that takes or gives an object"),
    ("x = part.K", "the name part as a value"),
    ("q = R()", "the type R (a class without __init__)"),
])
def test_what_nobody_does_with_an_object_yet(lowered: Lower, body: str, what: str) -> None:
    source = ("import part\nfrom tpy import Own, copy\nfrom tpy.extern import native\n"
              "class P:\n" + INIT + "class R:\n    pass\n@native\ndef g(p: P) -> None: ...\n"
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
])
def test_an_object_that_cannot_be_moved(lowered: Lower, body: str, line: int) -> None:
    """Refused where it is made, wherever that is: it may be given a place it has to be moved to."""
    source = ("from tpy import nomove\nMARK\nclass P:\n    n: int32\n"
              "    def __init__(self, n: int32) -> None:\n        self.n = n\n"
              "def look(p: P) -> None:\n    pass\n"
              "def f(c: bool) -> None:\n" + "".join(f"    {x}\n" for x in body.splitlines()))
    lowered(source.replace("MARK", ""), real=True)
    # The program has two lines before its own.
    assert (f"__main__:{11 + line}: an object of P, which cannot be moved,"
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
    assert told(lowered, P + "from part import g\ng(P(1, 'a'))\n", real=True, part=part) == [
        f"__main__:{P.count(chr(10)) + 4}: an object as this argument"]
