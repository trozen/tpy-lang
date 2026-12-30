# Constructors: which fields get their values first, and what the rest of the body does. The other
# files: fields of every type, what a constructor is given, and branches, loops and a `return`.
from tpy import *
from part_calls import calls
from part_fields import fields
from part_ways import ways

last = ""
bits = b""
big: int = 0


class Plain:
    b: int32
    a: int32
    name: str

    def __init__(self, a: int32, name: str) -> None:
        self.b = a * 2
        # It reads a field that has its value already.
        self.a = self.b + 1
        self.name = name
        self.add(a)

    def add(self, a: int32) -> None:
        self.a += a


class Tagged:
    name: str
    tag: str

    def __init__(self, name: str) -> None:
        self.name = name
        # The parameter gets another text, the field keeps the first.
        name = name + ", long enough for the heap"
        self.tag = name


class Twice:
    n: int32

    def __init__(self) -> None:
        self.n = one()
        self.n = self.n + one()


class Loud:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n
        print("__init__", "made")
        print("__init__", n)


class Ordered:
    a: int32
    b: int32

    def __init__(self) -> None:
        # In the order of the statements, not of the fields.
        self.b = say(1)
        self.a = say(2)


class Taken:
    n: int32

    # It takes an object of another class, and changes it.
    def __init__(self, t: Twice, by: int32) -> None:
        t.n += by
        self.n = t.n


# These three change the variable whose value they are given.
class Text:
    text: str

    def __init__(self, text: str) -> None:
        global last
        last = "changed in the constructor, long enough for the heap"
        self.text = text


class Raw:
    raw: bytes

    def __init__(self, raw: bytes) -> None:
        global bits
        bits = b"changed"
        self.raw = raw


class Big:
    big: int

    def __init__(self, n: int) -> None:
        global big
        big = 1
        self.big = n


class Empty:
    def __init__(self) -> None:
        pass

    def two(self) -> int32:
        return 2


def one() -> int32:
    print("one", "one")
    return 1


def say(n: int32) -> int32:
    print("say", n)
    return n


def dropped(n: int32) -> None:
    # Nobody takes the object. In C++ `Loud(n);` alone would declare a variable.
    Loud(n)
    Loud(n + 1)


def plain() -> None:
    p = Plain(3, "plain")
    q = Plain(4, "other")
    # Each object has fields of its own.
    q.add(10)
    q.name += "!"
    print("Plain", p.a)
    print("Plain", p.b)
    print("Plain", q.a)
    print("Plain", q.name)
    print("Plain", p.name)


def one_argument() -> None:
    global last, bits, big
    last = "a text, long enough for the heap"
    # The value is copied before the call. `Text(copy);` would declare a variable in C++.
    t = Text(last)
    print("one text", t.text)
    print("one text", last)
    bits = b"some bytes"
    r = Raw(bits)
    print("one bytes", r.raw)
    big = 100000000000000000000
    k = Big(big)
    print("one int", k.big)


def main() -> None:
    plain()
    t = Tagged("abc")
    print("Tagged", t.name)
    print("Tagged", t.tag)
    w = Twice()
    # The constructor changes the object that it is given.
    print("Taken", Taken(w, 5).n)
    print("Taken", w.n)
    dropped(4)
    o = Ordered()
    print("Ordered", o.a - o.b)
    print("Empty", Empty().two())
    one_argument()
    fields()
    calls()
    ways()


main()
