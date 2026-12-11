# An extern "C" prototype follows every class of the module, so a C
# signature naming a constrained generic builds; and filled tuple, union
# and optional-tuple defaults name the class the default names where it is
# written, whatever the caller's scope binds.
from typing import overload
from tpy import Ptr, ValueType, int32
from tpy.extern import export
from typing import Protocol


class Readable(Protocol):
    def read(self) -> int32: ...


class Src:
    def __init__(self) -> None:
        pass

    def read(self) -> int32:
        return 3


class Holder[T: Readable]:
    def __init__(self) -> None:
        pass


# A C signature naming a constrained generic: `Src` meets the bound only
# once it is complete.
@export(binding="C")
def process(p: Ptr[Holder[Src]]) -> int32:  # tpyc: ok
    return 3


class Mark(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


# A filled tuple, union and optional tuple: their parts and conversions
# name what the default names where it is written.
def tup(d: tuple[Mark, int32] = (Mark(7), 3)) -> int32:  # tpyc: ok
    return d[0].v + d[1]


def uni(u: Mark | int32 = Mark(7)) -> int32:  # tpyc: ok
    if isinstance(u, Mark):
        return u.v + 100
    return u


def opt_tup(o: tuple[Mark, int32] | None = (Mark(7), 4)) -> int32:  # tpyc: ok
    if o is None:
        return -1
    return o[0].v + o[1]


def shadowed_shapes() -> None:
    print("shapes", tup(), uni(), opt_tup())
    Mark = 5
    # filled after the local of the class's name is declared
    print("shapes class", uni(), tup(), opt_tup(), Mark)


def written_shapes() -> None:
    print("written", tup((Mark(7), 3)), uni(Mark(7)), opt_tup((Mark(7), 4)))


class Wrapped(ValueType):
    m: Mark

    def __init__(self, m: Mark) -> None:
        self.m = m


# An `@overload` copy omitting a defaulted parameter of the
# implementation binds it to the default, which names what it names where
# it is written, not the copy's parameter of the same name.
@overload
def over(Mark: int32) -> int32: ...
@overload
def over(Mark: int32, w: Wrapped) -> int32: ...
def over(Mark: int32, w: Wrapped = Wrapped(Mark(7))) -> int32:  # tpyc: ok
    return Mark + w.m.v + 1


def main() -> None:
    shadowed_shapes()
    written_shapes()
    print("overload", over(10))
    print("overload written", over(10, Wrapped(Mark(7))))
