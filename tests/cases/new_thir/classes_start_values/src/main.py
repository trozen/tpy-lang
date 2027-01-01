# What the fields of a new object hold before `__init__` stores them: the defaults of the class.
# Each object is changed; another new one has to start with the default again.
from tpy import *
from limits import LIMIT, NAME, Far
import part_made
import part_parameters


class Item:
    # Each kind of constant, written out, named or worked out.
    k: int32 = LIMIT
    m: int32 = 1 << 4
    low: int32 = -2147483648
    f: float = 3
    b: bool = True
    big: int = 100000000000000000000000
    s: str = "x\0y"
    t: str = NAME
    raw: bytes = b"a\0"

    def change(self) -> None:
        self.k += 1
        self.m -= 1
        self.low += 1
        self.f /= 2
        self.b = not self.b
        self.big += 1
        self.s += "z, long enough for the heap"
        self.t += "!"
        self.raw += b"b"

    def show(self) -> None:
        print("k", self.k)
        print("m", self.m)
        print("low", self.low)
        print("f", self.f / 2)
        print("b", self.b)
        print("big", self.big)
        print("s", len(self.s))
        print("t", self.t)
        print("raw", self.raw)


class Point:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Before:
    # `n` reads a default: C++ gives a field that no statement stores its default in its turn.
    first: int32 = 7
    n: int32

    def __init__(self, x: int32) -> None:
        self.n = self.first + x


class Object:
    first: int32 = 7
    p: Point

    def __init__(self, x: int32) -> None:
        # An object that is made from a default.
        self.p = Point(self.first + x)
        self.p.n += 1


class Stored:
    n: int32 = 8
    m: int32 = 9
    p: Point

    def __init__(self, x: int32) -> None:
        # The default of the field itself is read, then that of one that is stored later.
        self.n = self.n + x
        self.p = Point(self.m)
        self.m = 1


class Sometimes:
    n: int32 = 5

    def __init__(self, yes: bool) -> None:
        if yes:
            self.n += 1


def function() -> None:
    a = Item()
    a.change()
    a.show()
    Item().show()


def constructor() -> None:
    b = Before(1)
    b.first = 20
    print("before", b.n)
    print("before", Before(b.first).n)
    print("object", Object(1).p.n)
    s = Stored(1)
    s.p.n += s.m
    print("stored", s.n)
    print("stored", s.p.n)
    print("sometimes", Sometimes(True).n + Sometimes(False).n)


# Module code: the object of a variable of the module, and one whose class is in another module.
G = Item()
G.k += 10
H = G
H.k += 10
print("module", G.k)
F = Far()
F.n += 1
print("module", F.n + Far().n + F.m)
function()
constructor()
part_made.main()
part_parameters.main()
print("module", part_parameters.Sized().up())
