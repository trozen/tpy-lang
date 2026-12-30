# A name that only looks at a text, `int` or bytes of an object that a call gives, where an operand of
# that call has to be worked out first. What the name looks at is the field, not a copy of it that is
# gone with the statement. It is read after later statements.
from tpy import *


class P:
    n: int32
    name: str
    big: int
    raw: bytes

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name + ", long enough for the heap"
        self.big = 100000000000000000000000000000000000000000
        self.raw = b"some bytes, long enough for the heap"

    def tag(self) -> int32:
        # In a method.
        s = chosen(self, self.n, bump(self)).name
        self.n += 1
        print("tag", s)
        return len(s)


class Shown:
    text: str

    def __init__(self, p: P) -> None:
        # In a constructor, once for a field, which has a text of its own, and once for a name.
        self.text = chosen(p, p.n, bump(p)).name
        s = chosen(p, p.n, bump(p)).name
        p.n += 1
        print("Shown", s)


def noisy(p: P) -> P:
    p.n += 1
    print("noisy", p.n)
    return p


def second(a: P, b: P) -> P:
    return b


def bump(p: P) -> int32:
    p.n += 1
    return p.n


def chosen(p: P, k: int32, m: int32) -> P:
    return p


def two_calls(p: P, q: P) -> None:
    # `noisy(p)` runs first and is kept.
    s = second(noisy(p), noisy(q)).name
    p.n += 1
    print("two_calls", s)


def a_number(p: P) -> None:
    # `p.n` is read before `bump` changes it.
    s = chosen(p, p.n, bump(p)).name
    p.n += 1
    print("a_number", s)


def int_and_bytes(p: P) -> None:
    b = chosen(p, p.n, bump(p)).big
    r = chosen(p, p.n, bump(p)).raw
    p.n += 1
    print("int_and_bytes", b)
    print("int_and_bytes", r)


def later(p: P, s: str, c: bool) -> None:
    t = "none"
    if c:
        # Names that looked at something else before: a local and a parameter.
        t = chosen(p, p.n, bump(p)).name
        s = chosen(p, p.n, bump(p)).name
    p.n += 1
    print("later", t)
    print("later", s)


def in_a_loop(p: P) -> None:
    for i in range(2):
        s = chosen(p, p.n, bump(p)).name
        p.n += i
        print("in_a_loop", s)


def compared(p: P) -> None:
    # The text between the two others is read once, so it gets a hidden name, which only looks.
    print("compared", "a" < chosen(p, p.n, bump(p)).name < "z")
    "a" < chosen(p, p.n, bump(p)).name < "z"
    print("compared", p.n)
    # The same in a condition, which is worked out again in each round.
    while "a" < chosen(p, p.n, bump(p)).name < "z":
        p.name = "~" + p.name
    print("compared", p.n)


def looks() -> None:
    p = P(1, "one")
    q = P(2, "two")
    two_calls(p, q)
    a_number(p)
    int_and_bytes(q)
    later(p, "nothing", True)
    later(p, "nothing", False)
    in_a_loop(q)
    n = p.tag()
    print("tag", n)
    t = Shown(q)
    print("Shown", t.text)
    compared(P(3, "three"))
    print("n", p.n)
    print("n", q.n)
