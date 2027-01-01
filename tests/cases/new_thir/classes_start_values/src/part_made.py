# Classes without `__init__`, whose new objects get their fields from statements. What a new one
# has before that, which under CPython is nothing, is in `classes_in_classes_differences`,
# `part_unset.py`.
from tpy import *
from limits import Far


class Bare:
    n: int32
    name: str


class Quiet:
    n: int32

    def __init__(self, n: int32 = 3, name: str = "q") -> None:
        self.n = n + len(name)


class Holder:
    bare: Bare
    quiet: Quiet
    far: Far
    k: int32 = 2

    def fill(self, n: int32) -> "Holder":
        # Method: a new object without `__init__` for a field.
        self.bare = Bare()
        self.bare.n = n
        self.bare.name = "filled"
        self.quiet = Quiet()
        self.far = Far()
        return self


class Outer:
    holder: Holder

    def __init__(self) -> None:
        # Constructor: an object of a class without `__init__`, which is filled at once.
        self.holder = Holder()
        self.holder.fill(4)


class Needs:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


# Nobody can make one: `Needs` wants an argument. It is no error as long as nobody tries.
class Never:
    needs: Needs


def main() -> None:
    b = Bare()
    b.n = 1
    b.name = "bare"
    c = b
    c.n += 1
    print("bare", b.n)
    h = Holder()
    h.fill(5).bare.n += 1
    h.quiet.n += 1
    h.far.n += 1
    print("holder", h.bare.n)
    print("holder", h.bare.name)
    print("holder", h.quiet.n)
    print("holder", h.far.n + Far().n)
    h.k += 1
    print("holder", h.k)
    o = Outer()
    g = o.holder
    g.bare.n += 3
    print("outer", o.holder.bare.n)
