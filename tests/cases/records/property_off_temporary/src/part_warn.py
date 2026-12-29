# A borrowing getter off a temporary, bound past the statement, warns as its
# method twin does (BUGS.md#readonly-borrow-of-temporary-receiver); bind `h = mk()` first.
from typing import Iterator

from tpy import Own, int32, readonly


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


G = [1, 2]


class Child:
    rec: Rec
    ys: list[int32]

    def __init__(self) -> None:
        self.rec = Rec(5)
        self.ys = [3]

    @property
    def data(self) -> list[int32]:
        return self.ys


class H:
    xs: list[int32]
    child: Child

    def __init__(self) -> None:
        self.xs = [1, 2]
        self.child = Child()

    @property
    def items(self) -> list[int32]:
        return self.xs

    @property
    def ch(self) -> Child:
        return self.child

    @property
    def mixed(self) -> list[int32]:
        if len(self.xs) > 1:
            return self.xs
        return G


def mk() -> Own[H]:
    return H()


def keep(r: Rec) -> Rec:
    return r


class Bag:
    def __add__(self, o: Rec) -> readonly[Rec]:
        return o

    def pick(self, o: Rec) -> Rec:
        return o

    # generator frame local off a temporary argument: the frame holds the
    # temporary in a slot of its own until the statement's resume, so the read
    # after the yield is sound; the warning is false
    # (BUGS.md#frame-temporary-argument-false-warning)
    def walk(self) -> Iterator[int32]:
        x = self.pick(Rec(3))  # tpyc: warning(/Result borrows from temporary argument/)
        yield 1
        yield x.n


class ItemBag:
    items: list[Rec]

    def __init__(self) -> None:
        self.items = [Rec(10)]

    def __getitem__(self, i: int32) -> Rec:
        return self.items[i]


def make_bag() -> Own[ItemBag]:
    return ItemBag()


def frame_method_warn() -> Iterator[int32]:
    # generator frame local off a borrowing method call on a temporary
    # receiver: warned as the plain local is (the receiver dies with the
    # statement), and never read after the statement
    x = make_bag().__getitem__(0)  # tpyc: warning(/temporary receiver/)
    yield 0


def frame_warn() -> Iterator[int32]:
    # generator frame local off a temporary receiver: warned as the plain
    # local is, and never read after the statement
    p = mk().items  # tpyc: warning(/Result borrows from temporary/)
    yield 0


def main() -> None:
    # local decl
    p = mk().items  # tpyc: warning(/Result borrows from temporary/)
    print("decl")
    # field read through the getter
    z = mk().ch.rec  # tpyc: warning(/Result borrows from temporary/)
    print("field_read")
    # an argument a bodied callee hands back
    r = keep(mk().ch.rec)  # tpyc: warning(/Result borrows from temporary/)
    print("kept_arg")
    # an operand a dunder hands back
    b = Bag()
    y = b + mk().ch.rec  # tpyc: warning(/Result borrows from temporary/)
    print("operand")
    # a getter lending its own field or a global
    q = mk().mixed  # tpyc: warning(/Result borrows from temporary/)
    print("mixed")
    # a getter chain: the inner getter lends the outer temporary's storage
    xs = mk().ch.data  # tpyc: warning(/Result borrows from temporary/)
    print("chain")
    for n in frame_warn():
        print("frame_warn:", n)
    for n in frame_method_warn():
        print("frame_method_warn:", n)
    for n in Bag().walk():
        print("frame_arg:", n)
    hoisted()


def hoisted() -> None:
    try:
        # branch-first decl, predeclared above the `try`
        v = mk().items  # tpyc: warning(/Result borrows from temporary/)
    except ValueError:
        return
    print("hoisted")
