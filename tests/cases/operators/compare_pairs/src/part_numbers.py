# Every comparison operator over pairs of numeric types: the result is the
# mathematical one whatever the widths and signs.
from tpy import float32, int32, int64, uint32, uint8


def int32_int32(a: int32, b: int32) -> None:
    print("int32_int32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int32_uint8(a: int32, b: uint8) -> None:
    print("int32_uint8", a == b, a != b, a < b,  # tpyc: warning(/signed and unsigned/)
          a <= b, a > b, a >= b)  # tpyc: warning(/signed and unsigned/)


def int32_int(a: int32, b: int) -> None:
    print("int32_int", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int32_float(a: int32, b: float) -> None:
    print("int32_float", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int64_uint32(a: int64, b: uint32) -> None:
    print("int64_uint32", a == b, a != b, a < b,  # tpyc: warning(/signed and unsigned/)
          a <= b, a > b, a >= b)  # tpyc: warning(/signed and unsigned/)


def int64_int(a: int64, b: int) -> None:
    print("int64_int", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def uint8_int32(a: uint8, b: int32) -> None:
    print("uint8_int32", a == b, a != b, a < b,  # tpyc: warning(/signed and unsigned/)
          a <= b, a > b, a >= b)  # tpyc: warning(/signed and unsigned/)


def uint8_int(a: uint8, b: int) -> None:
    print("uint8_int", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def uint8_float(a: uint8, b: float) -> None:
    print("uint8_float", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def uint8_float32(a: uint8, b: float32) -> None:
    print("uint8_float32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def uint32_int64(a: uint32, b: int64) -> None:
    print("uint32_int64", a == b, a != b, a < b,  # tpyc: warning(/signed and unsigned/)
          a <= b, a > b, a >= b)  # tpyc: warning(/signed and unsigned/)


def uint32_int(a: uint32, b: int) -> None:
    print("uint32_int", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def uint32_float(a: uint32, b: float) -> None:
    print("uint32_float", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int_int32(a: int, b: int32) -> None:
    print("int_int32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def main() -> None:
    int32_int32(-1, 2)
    int32_int32(2, -1)
    int32_uint8(-1, 200)
    int32_uint8(2, 2)
    int32_int(-1, 10 ** 20)
    int32_int(2, -1)
    int32_float(-1, -1.5)
    int32_float(2, 2.0)
    int64_uint32(3, 3000000000)
    int64_uint32(-2, 2)
    int64_int(3, 10 ** 20)
    int64_int(-2, -1)
    uint8_int32(2, 2)
    uint8_int32(200, -1)
    uint8_int(2, 10 ** 20)
    uint8_int(200, -1)
    uint8_float(2, -1.5)
    uint8_float(200, 2.0)
    uint8_float32(2, 2.5)
    uint8_float32(200, 2.0)
    uint32_int64(2, -2)
    uint32_int64(3000000000, 3)
    uint32_int(2, 10 ** 20)
    uint32_int(3000000000, -1)
    uint32_float(2, -1.5)
    uint32_float(3000000000, 2.0)
    int_int32(-1, 2)
    int_int32(10 ** 20, -1)
