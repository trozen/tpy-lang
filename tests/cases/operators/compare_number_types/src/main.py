# Two numbers of different types compare in the one that has every value of the
# other, as in CPython; the values are ones another type would answer wrong.
from tpy import (float32, int8, int16, int32, int64, readonly, uint8, uint16,
                 uint32, uint64)
import part_casts
import part_constants
import part_enum
import part_lookups
import part_positions
import part_walrus


def signs(b8: int8, u8: uint8, i16: int16, u16: uint16, i: int32, u: uint32,
          n: int64) -> None:
    print("int16 uint8", i16 < u8, u8 > i16, i16 == u8, u8 != i16)  # tpyc: ok
    print("int32 uint16", i < u16, u16 > i, i == u16, u16 != i)  # tpyc: ok
    print("int64 uint32", n < u, u > n, n == u, u != n)  # tpyc: ok
    print("int64 int8", n <= b8, b8 >= n, n == b8, b8 != n)  # tpyc: ok


def widths(i: int32, n: int64, u: uint32, w: uint64, z: int) -> None:
    print("int32 int64", i < n, n < i, i == n, n >= i)  # tpyc: ok
    print("uint32 uint64", u < w, w < u, u == w, w >= u)  # tpyc: ok
    print("int64 int", n < z, z < n, n == z, z >= n)  # tpyc: ok
    print("uint64 int", w < z, z < w, w == z, z >= w)  # tpyc: ok


def floats(i: int32, u: uint32, u16: uint16, y: float32, x: float) -> None:
    print("int32 float", i < x, x < i, i == x, x >= i)  # tpyc: ok
    print("uint32 float", u < x, x < u, u == x, x >= u)  # tpyc: ok
    print("uint16 float32", u16 < y, y < u16, u16 == y, y >= u16)  # tpyc: ok
    print("float32 float", y < x, x < y, y == x, x >= y)  # tpyc: ok


def bools(b: bool, u8: uint8, u: uint32, n: int64, z: int, y: float32,
          x: float) -> None:
    print("bool ints", b == u8, u8 > b, b < u, n == b, b <= z)  # tpyc: ok
    print("bool floats", b == y, y > b, b < x, x == b)  # tpyc: ok


# An infinity and a NaN, beside each type that compares with a float.
def specials(i: int32, u16: uint16, b: bool, y: float32, x: float) -> None:
    print("special float", i < x, x < i, i == x, i != x, y >= x, b < x)  # tpyc: ok
    print("special float32", u16 < y, y < u16, u16 == y, y != u16, b <= y)  # tpyc: ok
    print("special constants", x < float("inf"), y == float("inf"), float("-inf") < i, float("nan") == i)  # tpyc: ok


# A readonly number is its number, on either side.
def readonlys(i: readonly[int32], n: readonly[int64], x: readonly[float],
              j: int64) -> None:
    print("readonly", i < n, n < i, i < j, j == i, i < x, x < i)  # tpyc: ok


class Held:
    i: readonly[int32]
    u8: readonly[uint8]

    def __init__(self, i: int32, u8: uint8):
        self.i = i
        self.u8 = u8


def readonly_fields(h: Held, r: readonly[Held], n: int64) -> None:
    print("readonly fields", h.i < n, n > r.i, r.u8 < r.i, h.i == h.u8, r.u8 < 300)  # tpyc: ok


def main() -> None:
    signs(-1, 255, -1, 65535, -1, 4294967295, -1)
    signs(1, 1, 1, 1, 1, 1, 1)
    widths(-1, 4294967295, 4294967295, 2**64 - 1, 2**64)
    widths(1, 1, 1, 1, 1)
    floats(2147483647, 4294967295, 65535, 65534.5, 2147483646.5)
    floats(-1, 1, 1, 1.0, -1.0)
    bools(True, 1, 4294967295, 1, 1, 1.0, 1.5)
    bools(False, 1, 0, -1, -1, 0.5, 0.0)
    specials(2147483647, 65535, True, float32(float("inf")), float("inf"))
    specials(-1, 0, False, float32(float("nan")), float("nan"))
    readonlys(-1, 4294967295, -0.5, -1)
    held = Held(-1, 255)
    readonly_fields(held, held, -1)
    part_constants.main()
    part_positions.main()
    part_lookups.main()
    part_walrus.main()
    part_enum.main()
    part_casts.main()


main()
