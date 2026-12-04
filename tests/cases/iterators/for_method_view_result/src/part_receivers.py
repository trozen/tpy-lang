# Receiver families of a view-returning method at a `for` head: Ptr, Box, Rc,
# structural and @dynamic protocols, a module-qualified call, a staticmethod
# and a classmethod.
from typing import Protocol
from tpy import int32, Span, Ptr, dynamic
from tplib import Box, Rc
from fixtures import L
import fixtures


class HasItems(Protocol):
    def items(self) -> Span[int32]: ...


@dynamic
class DynItems(Protocol):
    def items(self) -> Span[int32]: ...


class Tools:
    @staticmethod
    def view_of(xs: list[int32]) -> Span[int32]:
        return xs

    @classmethod
    def cview_of(cls, xs: list[int32]) -> Span[int32]:
        return xs


def by_proto(h: HasItems) -> int32:
    t = 0
    # structural protocol receiver
    for x in h.items():  # tpyc: ok
        t += x
    return t


def by_dyn(h: DynItems) -> int32:
    t = 0
    # @dynamic protocol receiver
    for x in h.items():  # tpyc: ok
        t += x
    return t


def main() -> None:
    l = L()
    p: Ptr[L] = l
    t = 0
    # Ptr receiver
    for x in p.items():  # tpyc: ok
        t += x
    print("ptr:", t)
    b = Box(L(2))
    t = 0
    # Box receiver
    for x in b.items():  # tpyc: ok
        t += x
    print("box:", t)
    r = Rc.new(L(4))
    t = 0
    # Rc receiver
    for x in r.items():  # tpyc: ok
        t += x
    print("rc:", t)
    print("proto:", by_proto(L()))
    print("dyn:", by_dyn(L()))
    xs = [5, 6]
    t = 0
    # module-qualified free function
    for x in fixtures.view(l):  # tpyc: ok
        t += x
    # staticmethod and classmethod
    for x in Tools.view_of(xs):  # tpyc: ok
        t += x
    for x in Tools.cview_of(xs):  # tpyc: ok
        t += x
    print("qualified:", t)
