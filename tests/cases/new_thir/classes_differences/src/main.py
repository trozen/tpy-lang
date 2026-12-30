# Where a program does something else than under CPython. An object that is used after it was handed
# over is copied, with a warning. A field that has no value yet is 0, where CPython raises an error.
from tpy import *

LONG = ", long enough for the heap"


class P:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def bump(self, by: int32) -> int32:
        self.n += by
        return self.n

    # The warning that nothing consumes the parameter is right, here and in `show`, `change` and
    # `both`: the object ends with the function.
    def eat(self, other: Own["P"]) -> int32:  # tpyc: warning(/never consumed/)
        s = self.name
        other.n = 50
        other.name = "eaten" + LONG
        print("eat", s)
        print("eat", self.name)
        return self.n


    def out(self) -> Own["P"]:
        # The caller still has the object.
        return self  # tpyc: warning(/copies P/)


class Late:
    n: int32
    m: int32
    big: int

    def __init__(self, c: bool) -> None:
        self.n = 1
        if c:  # tpyc: warning(/field 'm' is not init/) warning(/field 'big' is not init/)
            self.m = 7
            self.big = 5

    def sum(self) -> int:
        return self.m + self.big


class Early:
    a: int32
    b: int32

    def __init__(self) -> None:
        # `peek` reads a field that comes later.
        self.a = self.peek()  # tpyc: warning(/the method may access uninitialized fields/)
        self.b = 2

    def peek(self) -> int32:
        return self.b


def same(p: P) -> P:
    return p


def seen(p: readonly[P]) -> Own[P]:
    q = take(p)  # tpyc: warning(/copies P/)
    q.n += 1
    return q


def take(p: Own[P]) -> Own[P]:
    p.n += 1
    return p


def show(p: Own[P], k: int32) -> None:  # tpyc: warning(/never consumed/)
    print("show", p.n)
    print("show", k)


def change(p: Own[P], q: P) -> None:  # tpyc: warning(/never consumed/)
    s = q.name
    p.name = "changed" + LONG
    print("change", s)
    print("change", q.name)


def given(a: P, c: bool) -> Own[P]:
    q = a
    if c:
        q = P(2, "two" + LONG)
    return q  # tpyc: warning(/copies P/)


def both(a: Own[P], b: Own[P]) -> Own[P]:  # tpyc: warning(/never consumed/)
    b.n = 9
    return a


g = P(1, "of the module" + LONG)


def renamed(p: Own[P]) -> Own[P]:
    p.name = "renamed" + LONG
    return p


def from_module() -> Own[P]:
    return g  # tpyc: warning(/copies P/)


def of_module() -> None:
    # The object of the module is copied, not changed, so `s` may look at its text all the time.
    s = g.name
    a = renamed(g)  # tpyc: warning(/copies P/)
    q = g
    b = renamed(q)  # tpyc: warning(/copies P/)
    c = from_module()
    c.name = "changed" + LONG
    d = g.out()
    d.name = "also changed" + LONG
    print("of_module", s)
    print("of_module", g.name)
    print("of_module", a.name)
    print("of_module", b.name)
    print("of_module", c.name)
    print("of_module", d.name)


def copies() -> None:
    a = P(7, "seven" + LONG)
    b = take(a)  # tpyc: warning(/copies P/)
    a.n = 70
    print("copies", a.n)
    print("copies", b.n)
    r = same(a)
    c = take(same(r))  # tpyc: warning(/copies P/)
    c.n = 5
    print("copies", r.n)
    # The copy is made before `bump` runs.
    show(a, a.bump(1))  # tpyc: warning(/copies P/)
    change(a, a)  # tpyc: warning(/copies P/)
    change(a, r)  # tpyc: warning(/copies P/)
    n = a.eat(a)  # tpyc: warning(/copies P/)
    print("copies", n)
    d = given(a, False)
    d.n = 1
    print("copies", a.n)
    print("copies", given(a, True).name)
    # A name that may not change the object cannot give it away either.
    look: readonly[P] = a
    e = take(look)  # tpyc: warning(/copies P/)
    a.n = 33
    print("readonly", e.n)
    # The object in `a` stays as it is.
    print("readonly", seen(a).n)
    print("readonly", a.n)
    z = a
    print("copies", both(a, z).n)  # tpyc: warning(/copies P/)
    print("copies", z.n)


def main() -> None:
    copies()
    of_module()
    print("Late", Late(True).sum())
    # Nothing has given these fields a value.
    print("Late", Late(False).sum())
    print("Early", Early().a)


main()
