# Whole numbers of one type and of two.
from tpy import *


def wider(a: int64, b: int32) -> int64:
    # The smaller type is widened, on either side.
    return a + b - (b - a)


def small(x: uint8, y: uint8) -> int32:
    # Numbers this small are added up as int32: 200 + 100 is no error.
    return x + y - x * y


def quotients(a: int32, b: int32):
    # Rounded down, also of negative numbers; the rest has the sign of `b`.
    print(a // b)
    print(a % b)


def by_constant(x: int64) -> int64:
    # The divisor is known: nothing checks that it is not 0.
    return x // 7 * 10 + x % 7


def by_minus_one(x: int32) -> int32:
    return x // -1


def small_quotients(x: uint8, y: uint8) -> int32:
    return x // y * 10 + x % y


def large(x: uint64, y: uint64) -> uint64:
    return (x - y) * 2 // y + x % y


def negated(x: int64) -> int64:
    return -(+x)


def in_place(x: uint8) -> uint8:
    x += 1
    x *= 2
    return x


def compared(a: int64, b: int64, c: uint64, d: uint8):
    print(a < b)
    print(b >= a)
    # The constant is one of the other side's type.
    print(a < 5)
    print(c != 18446744073709551615)
    print(200 <= d)


def large_constants():
    a: uint64 = 18446744073709551615
    b: int64 = -9223372036854775808
    c: int64 = 5000000000
    print(a)
    print(b)
    print(c)
    print(b + 1)


def counted(n: int64) -> int64:
    total: int64 = 0
    for i in range(n):
        total += i
    return total


def known_divisor(a: int32, b: int32):
    if b != 0:
        # Nobody looks at the divisor again.
        print(a // b)
        print(a % b)


def divided_in_place(a: int64, b: int32, x: float) -> float:
    a //= b
    a %= 100
    x /= a
    x //= 0.25
    x %= 3.0
    return x


def between(low: int64, high: uint64) -> bool:
    # The middle is a constant of another type on each side.
    return low < 5000000000 < high


def into_wider(n: int32) -> int64:
    i: int64 = 12
    for i in range(n):
        print(i)
    return i


def of_unsigned(x: uint8, u: uint64):
    for i in range(x):
        print(i)
    for k in range(u, u + 2):
        print(k)
    # 300 is no uint8, and none of the numbers.
    for m in range(uint8(0), uint8(250), uint8(100)):
        print(m)


def integers():
    print(wider(5000000000, -7))
    print(small(200, 100))
    quotients(7, 2)
    quotients(-7, 2)
    quotients(7, -2)
    quotients(-7, -2)
    print(by_constant(-20))
    print(by_minus_one(5))
    print(small_quotients(17, 5))
    print(large(10, 4))
    print(negated(4))
    print(in_place(9))
    compared(-3, -2, 18446744073709551614, 7)
    large_constants()
    print(counted(5))
    known_divisor(-7, 2)
    print(divided_in_place(1000, -3, 50.5))
    print(between(1, 6000000000))
    print(into_wider(2))
    of_unsigned(2, 18446744073709551610)
