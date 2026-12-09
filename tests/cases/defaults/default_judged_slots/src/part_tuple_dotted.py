# A tuple Final read through its module only, and a class's own tuple
# constant: the read itself at every consumer -- a parameter default, its
# keyword fill, a field default, a short @overload's omitted parameter, the
# explicit argument and a local.
from typing import Final, overload
from tpy import int32
import tuple_mod
from tuple_mod import mut


def dotted(x: tuple[int32, int32] = tuple_mod.PAIR, y: int32 = 0) -> int32:  # tpyc: ok
    return x[0] * 10 + x[1] + y


class V:
    PAIR: Final[tuple[int32, int32]] = (1, 2)
    # The module's tuple at a field, as `self.t = tuple_mod.PAIR` stores it.
    t: tuple[int32, int32] = tuple_mod.PAIR  # tpyc: ok
    # The class's own tuple at a field, as `self.u = PAIR` stores it.
    u: tuple[int32, int32] = PAIR  # tpyc: ok

    def __init__(self) -> None:
        pass

    def f(self, p: tuple[int32, int32] = PAIR, y: int32 = 0) -> int32:  # tpyc: ok
        return p[0] * 10 + p[1] + y


class W:
    # Another class's tuple constant at a field, as `self.t = V.PAIR`.
    t: tuple[int32, int32] = V.PAIR  # tpyc: ok

    def __init__(self) -> None:
        pass


@overload
def short(y: int32) -> int32: ...
@overload
def short(y: int32, x: tuple[int32, int32]) -> int32: ...
# The short overload's omitted `x` is the module's tuple, read through it.
def short(y: int32, x: tuple[int32, int32] = tuple_mod.PAIR) -> int32:  # tpyc: ok
    return x[0] + y


def main() -> None:
    # Parameter default, keyword fill, explicit argument.
    print("tuple-dotted", dotted(), dotted(y=1),
          "twin", dotted(tuple_mod.PAIR), dotted(tuple_mod.PAIR, 1))  # tpyc: ok
    print("tuple-class", V().f(), V().f(y=1),
          "twin", V().f(V.PAIR), V().f(V.PAIR, 1))  # tpyc: ok
    # A local bound to the module's tuple, and the field.
    m = tuple_mod.PAIR  # tpyc: ok
    print("tuple-field", V().t, "twin", m)
    vp = V.PAIR
    print("tuple-own-field", V().u, W().t, "twin", vp)
    print("tuple-overload", short(1), "twin", short(1, tuple_mod.PAIR))  # tpyc: ok
    # A rebound non-Final module tuple read through its module, as the bare
    # imported name reads it.
    print("tuple-mut", dotted(tuple_mod.mut), "twin", dotted(mut))  # tpyc: ok
