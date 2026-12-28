# Floats, and whole numbers beside them.
from tpy import *


def arithmetic(x: float, y: float) -> float:
    return x * y - (x - y) + -x


def grouped(x: float, y: float, z: float):
    # Floats are not added up in another order: the results differ.
    print(x + y + z)
    print(x + (y + z))
    print(x - (y - z))
    print(x / (y * z))


def quotients(x: float, y: float):
    print(x / y)
    print(x // y)
    print(x % y)


def by_constant(x: float) -> float:
    return x / 2 + x // 2 - x % 2


def twice_negated(x: float) -> float:
    return -(-(+x))


def beside_integers(x: float, n: int32):
    print(x + n)
    print(n + x)
    print(x - n)
    print(n - x)
    print(x * n)
    print(n * x)
    print(x / n)
    print(n / x)
    print(x // n)
    print(n // x)
    print(x % n)
    print(n % x)


def of_integers(a: int64, b: int64, c: uint8, d: uint8, e: uint64):
    # `/` gives a float.
    print(a / b)
    print(c / d)
    print(e / e)
    # The nearest float to the quotient: the divisor itself is none.
    print(a / 9007199254740993)


def constants():
    print(3.5 + 1e22)
    print(7 / 2 + 1e22)
    print(9007199254740993 / 9007199254740991)
    print(-0.0)
    print(0.1 + 0.2)
    print(1e999)
    print(-1e999)
    print(5e-324)


def compared(x: float, y: float):
    print(x < y)
    print(y < x)
    print(x == 2)
    print(x != y)
    print(1.0 < x <= 2.5)


def single(x: float32, y: float32):
    print(x * y + 0.5)
    print(x < y)
    print(x == 1.5)
    # With a float it is one of 64 bits.
    wide: float = 0.1
    print(x + wide)
    print(-x)
    print(+x)


def default(x: float = 1.5) -> float:
    return x


def say(b: bool) -> bool:
    print(b)
    return b


def value(b: bool) -> float:
    if b:
        return 1.5
    return 0.5


def beside_a_saved_one(x: float, n: int32) -> float:
    # What the argument saves is declared inside of it, and it runs once.
    return x + value(n > 0 and say(n > 1) == say(n > 2))


def not_a_number():
    x = 1e999 - 1e999
    print(x)
    print(x == x)


def divides(yes: bool) -> float:
    if yes:
        return 1.0 / 0.0
    return 17.0


def whole(x: float = 3) -> float:
    return x


def nearest(x: float32 = 0.1250000074505806) -> float32:
    return x


def rounded_once(n: int64):
    # By way of a `float` the constant would be rounded twice, and to another number.
    a: float32 = 9007199791611905
    b: float32 = n
    print(a == b)
    print(float32(9007199791611905) == float32(n))


def constant_arithmetic():
    print(-7.5 % 2.0)
    print(-7.5 // 2.0)
    print(+1.5)
    print(float(0.1))


def floats():
    print(arithmetic(2.5, 4.0))
    grouped(1e16, 1.0, 1.0)
    quotients(7.5, 2.0)
    quotients(-7.5, 2.0)
    print(by_constant(7.0))
    print(twice_negated(1.5))
    beside_integers(2.5, 4)
    of_integers(7, 2, 1, 4, 18446744073709551615)
    constants()
    compared(2.0, 3)
    single(1.5, 2.0)
    print(default())
    print(default(3.0))
    print(beside_a_saved_one(1.0, 3))
    not_a_number()
    print(divides(False))
    print(whole() + 0.5)
    print(nearest() == nearest(0.1250000074505806))
    rounded_once(9007199791611905)
    constant_arithmetic()
