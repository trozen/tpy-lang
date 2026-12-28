# An uncopyable field is built once; one a base's `__init__` set is assignable
# in a branch (written out: BUGS.md#inherited-field-write-needs-default-ctor).
from __future__ import annotations
from tpy import Own, int32, nocopy


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k
        print("open", k)

    def __del__(self) -> None:
        pass


# Its own zero-argument `__init__` builds the field once.
class Opens:
    c: Closes

    def __init__(self) -> None:
        self.c = Closes(0)

    def __del__(self) -> None:
        print("opens gone")


class HoldG[T]:
    c: Closes
    xs: list[T]

    def __init__(self, k: int32) -> None:
        self.c = Closes(k)
        self.xs = []


class ParentG[T]:
    h: HoldG[T]

    def __init__(self) -> None:
        self.h = HoldG[T](1)


class ChildG[T](ParentG[T]):
    def __init__(self, b: bool) -> None:
        super().__init__()
        if b:
            self.h = HoldG[T](5)  # tpyc: ok
        else:
            self.h = HoldG[T](6)


@nocopy
class NoCopyBase:
    v: int32 = 0


# Its own `__copy__` answers for the base's `@nocopy`.
class Copies(NoCopyBase):
    w: int32 = 0

    def __copy__(self) -> Own[Copies]:
        c = Copies()
        c.v = self.v
        c.w = self.w
        return c


class InBranch:
    d: Copies

    def __init__(self, k: int32) -> None:
        if k > 1:  # tpyc: warning(/field 'd' is not .* default-constructed/)
            self.d = Copies()  # tpyc: ok
        else:
            self.d = Copies()
        self.d.w = k


def main() -> None:
    o = Opens()  # tpyc: ok
    print("opens", o.c.k)
    c = ChildG[int32](True)
    print("inherited generic", c.h.c.k)
    print("copies", InBranch(3).d.w)


main()
