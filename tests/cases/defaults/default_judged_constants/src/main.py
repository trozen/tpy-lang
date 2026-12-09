# Field and parameter defaults are compile-time constants the analyzer
# judges once, as the same expression in a local: whatever folds is the
# default (nested minus, integer literal arithmetic, a numeric constructor
# under any name, a Final read), and every use spells that one value.
from typing import Final
import tpy
from tpy import int8, int32, int64, uint8, float32
from tpy import int64 as wide
import part_dataclass
import part_child
import part_holes
import part_generic
import part_union
import part_named
import part_owned_views
import part_landing

K: Final[int32] = 7


class C:
    n: int32 = -(-5)  # tpyc: ok
    e: float = 1e400  # tpyc: ok
    w: int64 = wide(2)  # tpyc: ok
    f: float32 = float32(1.5)  # tpyc: ok
    s: int32 = 2 + 3  # tpyc: ok
    inv: int32 = ~5  # tpyc: ok
    sh: int32 = 1 << 4  # tpyc: ok
    g: uint8 = uint8(int32(5))  # tpyc: ok
    m: int32 = K  # tpyc: ok
    q: int64 = tpy.int64(6)  # tpyc: ok
    big: int32 = -int8(-128)  # tpyc: ok

    def __init__(self) -> None:
        pass

    # A method's default: minus over a constructor.
    def scaled(self, by: int64 = -int64(3)) -> int64:  # tpyc: ok
        return by * 2


def local_twins() -> None:
    # The same expressions as locals hold the same values.
    n: int32 = -(-5)
    w: int64 = wide(2)
    s: int32 = 2 + 3
    g: uint8 = uint8(int32(5))
    print("local", n, w, s, g)


# A function's defaults: minus over a constructor, an aliased constructor,
# integer literal arithmetic, a module-qualified constructor.
def fn(x: int64 = -int64(5), y: int64 = wide(2), z: int32 = 2 + 3,
       q: int64 = tpy.int64(4)) -> None:  # tpyc: ok
    print("fn", x, y, z, q)


# A Final read at a narrower slot holds the Final's value, which fits.
def narrow(x: int8 = K) -> int8:  # tpyc: ok
    return x


def kw_fill(x: uint8 = uint8(int32(5)), y: int32 = 0) -> None:
    print("kw", x, y)


def main() -> None:
    c = C()
    print("field", c.n, c.e, c.w, c.f, c.s, c.inv, c.sh, c.g, c.m, c.q, c.big)
    print("method", c.scaled(), c.scaled(4))
    local_twins()
    fn()
    fn(z=9)  # tpyc: ok
    print("narrow", narrow(), narrow(3))
    kw_fill(y=1)  # tpyc: ok
    part_dataclass.main()
    part_child.main()
    part_holes.main()
    part_generic.main()
    part_union.main()
    part_named.main()
    part_owned_views.main()
    part_landing.main()


main()
