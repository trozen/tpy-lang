# A builder places a nested def analyzed in another module: the copy refers
# to the defs its calls resolved to, it does not copy them (or their callees).
# `overload_default`: an overload default holding a constructor call analyzed
# in another module, each overload copy calling the same constructor.
from typing import overload
from tpy import int32
from chain import V, a2, base, make_v
from genmac import MakeKept, add_read


def placed() -> int32:
    m = MakeKept()
    n = m.build()  # tpyc: ok
    return n


def placed_twin() -> int32:
    def inner() -> int32:
        return a2()
    return inner()


# An overload whose implementation's default holds a constructor call
# analyzed in another module: each overload copy's default is its own node
# calling the same constructor.
@add_read
class Box:
    @overload
    def read(self, n: tuple[V, int32] = (V(), 1)) -> int32: ...


class BoxTwin:
    @overload
    def read(self, n: tuple[V, int32] = (V(), 1)) -> int32: ...
    def read(self, n: tuple[V, int32] = (V(), 1)) -> int32:
        return n[0].n


def main() -> None:
    print("kept_chain", base(), placed(), placed_twin())
    # The omitted argument takes the copy's own `(V(), 1)` default: 17.
    print("overload_default", Box().read(), BoxTwin().read(), make_v().n)  # tpyc: ok
