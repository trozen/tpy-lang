# `x in b` over a renamed member C++ picks among a `@dispatch` set again is
# the `b.__contains__(x)` call: the needle is pinned at the variant TPy
# picked (`str`, not `bool`), as the explicit call pins it -- for a member
# and for a free function alike. An undecorated
# binding `__contains__` keeps a global field's narrowing as its TPy twin's
# `__contains__` does, and as a `@pure` one does.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import dispatch, int32, pure, readonly
from tpy.extern import native
from part_contains import Bag, BareBag, Slot


class TwinBag:
    def __contains__(self, x: int32) -> bool:
        return x == 1


@native
class PinBag:
    def __init__(self) -> None: ...

    @dispatch
    @native("pin_has")
    @readonly
    def __contains__(self, v: str) -> bool: ...

    @dispatch
    @native("pin_has")
    @readonly
    def __contains__(self, v: bool) -> bool: ...


@native
class FreePinBag:
    def __init__(self) -> None: ...

    @dispatch
    @native("free_pin_has", function=True)
    @readonly
    def __contains__(self, v: str) -> bool: ...

    @dispatch
    @native("free_pin_has", function=True)
    @readonly
    def __contains__(self, v: bool) -> bool: ...


SLOT = Slot()


def main() -> None:
    pb = PinBag()
    # membership and the explicit call bind the same variant
    print("pin needle:", "x" in pb, pb.__contains__("x"))  # tpyc: ok
    fb = FreePinBag()
    # a free function: membership and the explicit call bind the same variant
    print("pin needle: free", "x" in fb, fb.__contains__("x"))  # tpyc: ok
    b1 = Bag()
    b2 = BareBag()
    if SLOT.n is not None:
        # undecorated binding: the narrowing of `SLOT.n` holds
        if 1 in b1:
            v = SLOT.n  # tpyc: type(int32)
            print("pin needle: undecorated", v)
    if SLOT.n is not None:
        # its TPy twin: the same
        if 1 in TwinBag():
            t = SLOT.n  # tpyc: type(int32)
            print("pin needle: twin", t)
    if SLOT.n is not None:
        # `@pure` binding: the narrowing of `SLOT.n` holds
        if 1 in b2:
            w = SLOT.n  # tpyc: type(int32)
            print("pin needle: pure", w + 1)
    SLOT.n = None
    print("pin needle: after", SLOT.n is None)
