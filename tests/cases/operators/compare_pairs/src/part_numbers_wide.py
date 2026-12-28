# Every comparison operator over pairs of numeric types, continued.
from tpy import float32, int32, int64, uint32, uint8


def int_int64(a: int, b: int64) -> None:
    print("int_int64", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int_uint8(a: int, b: uint8) -> None:
    print("int_uint8", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int_uint32(a: int, b: uint32) -> None:
    print("int_uint32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int_int(a: int, b: int) -> None:
    print("int_int", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def int_float(a: int, b: float) -> None:
    print("int_float", float(a) == b, float(a) != b, float(a) < b,
          float(a) <= b, float(a) > b, float(a) >= b)


def float_int32(a: float, b: int32) -> None:
    print("float_int32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float_uint8(a: float, b: uint8) -> None:
    print("float_uint8", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float_uint32(a: float, b: uint32) -> None:
    print("float_uint32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float_int(a: float, b: int) -> None:
    print("float_int", a == float(b), a != float(b), a < float(b),
          a <= float(b), a > float(b), a >= float(b))


def float_float(a: float, b: float) -> None:
    print("float_float", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float_float32(a: float, b: float32) -> None:
    print("float_float32", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float32_uint8(a: float32, b: uint8) -> None:
    print("float32_uint8", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def float32_float(a: float32, b: float) -> None:
    print("float32_float", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def main() -> None:
    int_int64(-1, -2)
    int_int64(10 ** 20, 3)
    int_uint8(-1, 200)
    int_uint8(10 ** 20, 2)
    int_uint32(-1, 3000000000)
    int_uint32(10 ** 20, 2)
    int_int(-1, 10 ** 20)
    int_int(10 ** 20, -1)
    int_float(-1, -1.5)
    int_float(10 ** 20, 2.0)
    float_int32(2.0, 2)
    float_int32(-1.5, -1)
    float_uint8(2.0, 200)
    float_uint8(-1.5, 2)
    float_uint32(2.0, 3000000000)
    float_uint32(-1.5, 2)
    float_int(2.0, 10 ** 20)
    float_int(-1.5, -1)
    float_float(2.0, -1.5)
    float_float(-1.5, 2.0)
    float_float32(2.0, 2.5)
    float_float32(-1.5, 2.0)
    float32_uint8(2.0, 200)
    float32_uint8(2.5, 2)
    float32_float(2.0, -1.5)
    float32_float(2.5, 2.0)
