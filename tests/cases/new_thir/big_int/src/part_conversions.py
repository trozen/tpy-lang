# Numbers of fixed size as an `int` and back.
from tpy import *


def widened(a: int8, b: uint8, c: int32, d: int64, e: uint64):
    print(int(a))
    print(int(b))
    print(int(c))
    print(int(d))
    print(int(e))
    # Two types that no other has the values of both of.
    print(int(d) - int(e))


def narrowed(n: int):
    print(int(int8(n)))
    print(int32(n))
    print(int64(n))
    print(uint8(n + 128))
    print(uint64(n + 128))


def largest(n: int):
    print(uint64(n * 2 + 1))
    print(int64(n))
    print(int64(-n - 1))


def of_a_sum(n: int, k: int32) -> int32:
    return int32(n * n - k) + 1


def counted(n: int) -> int:
    all: int = 0
    for i in range(int32(n)):
        all += i
    return all


def passed(k: int32) -> int:
    # The int32 becomes an `int` where one is due.
    n: int = k
    n = k + 1
    return n


def of_int32(k: int32) -> int32:
    return k


def narrowed_unwritten(k: int32, n: int) -> int32:
    # An int32 is due in each of these, so the `int` is checked.
    k += n
    a: int32 = n
    print(k)
    print(a)
    print(of_int32(n))
    return n


def as_float(n: int) -> float:
    # A float is due: the one next to the `int`.
    return n


def among_floats(x: float, n: int):
    print(x + n)
    print(x + -n * n)
    x += n
    print(x)
    y: float = n
    print(y / 4)
    print(float(n) + 0.25)


def conversions():
    widened(-128, 255, -2147483648, 9223372036854775807, 18446744073709551615)
    narrowed(-128)
    narrowed(127)
    largest(9223372036854775807)
    print(of_a_sum(10000, 7))
    print(counted(5))
    print(passed(8))
    print(int(5))
    print(int(int(5)))
    print(int32(7))
    print(narrowed_unwritten(1, 2147483000))
    print(as_float(9007199254740993) + 0.0)
    print(as_float(-7) + 0.0)
    among_floats(0.5, 3)
