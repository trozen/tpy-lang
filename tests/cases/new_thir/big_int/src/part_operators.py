# Arithmetic and comparisons of `int`, also beside an int32.
from tpy import *

from fixtures import say


def arithmetic(a: int, b: int):
    print(a + b)
    print(a - b)
    print(a * b)
    print(a // b)
    print(a % b)
    print(a / b)
    print(-a)
    print(+a)


def beside_an_int32(a: int, k: int32):
    print(a + k)
    print(k + a)
    print(a - k)
    print(k - a)
    print(a * k)
    print(k * a)
    print(a // k)
    print(k // a)
    print(a % k)
    print(k % a)
    print(a / k)
    print(k / a)


def grouped(a: int, b: int, c: int):
    print(a - b - c)
    print(a - (b - c))
    print(a * (b + c))
    print(a // (b * c))
    print(a * (b // c))
    print(a % (b % c))
    print(-(a + b) * c)
    print(-(-a))
    print(-3 * a - -5)


def in_place(a: int, k: int32) -> int:
    a += k
    a *= a
    a -= 7
    a //= k
    a %= 1000000007
    a += 100000000000000000000
    return a


def compared(a: int, b: int, k: int32):
    print(a < b)
    print(a <= b)
    print(a > b)
    print(a >= b)
    print(a == b)
    print(a != b)
    print(a == k)
    print(k < a)
    print(a >= 3)
    print(3 != a)
    print(-10000000000 < a)


def chained(a: int, b: int, k: int32):
    print(a < b < 100000000000000000000)
    print(0 < a <= k)
    print(a < say(b) < say(a + b))
    print(b < say(a) < say(b))


def power(base: int, times: int32) -> int:
    r: int = 1
    for i in range(times):
        r *= base
    return r


def exact_quotients():
    # The float next to the quotient, which that of two floats is not.
    print(power(2, 53) / 3)
    print((power(2, 53) + 1) / (power(2, 53) - 1))
    print(power(10, 30) / (power(10, 29) + 1))
    print(power(10, 400) / power(10, 399))
    print(7 / 2 + power(3, 5) / 2)
    # Halfway between two of the smallest floats: each goes to the even one, the first to -0.0.
    print(-1 / power(2, 1075))
    print(-3 / power(2, 1075))


def operators():
    arithmetic(17, 5)
    arithmetic(-17, 5)
    arithmetic(17, -5)
    arithmetic(-123456789012345678901234567890, 987654321098765432109)
    beside_an_int32(100000000000000000000, 7)
    beside_an_int32(-5, 3)
    grouped(100000000000000000000, 30000000000000000000, 7)
    print(in_place(3, 11))
    print(in_place(-300000000000000000000, 2))
    compared(3, 100000000000000000000, 3)
    compared(-10000000000, -10000000000, -1)
    chained(3, 100000000000000000, 3)
    exact_quotients()
