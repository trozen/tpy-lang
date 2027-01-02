# Setters of imported classes: of a module imported directly, of a class with
# the name of a class here, and across an import cycle.
from tpy import int32
from fixtures import B, C
import setters
import ring_a
import ring_b


class Same:
    same: int32
    c: C | None

    def __init__(self) -> None:
        self.same = 0
        self.c = C(6)


def known(h: setters.Near, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("known", v)
            except AttributeError:
                print("known None")
            h.near = x


# The class of `w` is not known where the loop is entered.
def unknown(x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("unknown", v)
            except AttributeError:
                print("unknown None")
            w = setters.mk_near()
            w.near = x


# `setters.Same` has a setter `same`; this module's `Same` has a field.
def same_name(h: Same) -> None:
    if h.c is not None:
        for i in range(2):
            print("same name", h.c.n)  # tpyc: ok
            h.same = i


def main() -> None:
    known(setters.Near(), B(1))
    unknown(B(1))
    same_name(Same())
    ring_a.known(ring_b.Ring(), ring_a.Node())
    ring_a.unknown(ring_a.Node())
