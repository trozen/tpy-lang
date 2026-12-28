# Constants of the type `int`, of every size that is written in another way in C++.
from tpy import *


def same(n: int = 7) -> int:
    return n


def large(n: int = 100000000000000000000) -> int:
    return n


def constants():
    print(same(1))
    print(same(-1))
    print(same(2147483647))
    print(same(-2147483647))
    print(same(-2147483648))
    print(same(2147483648))
    print(same(9223372036854775807))
    print(same(-9223372036854775807))
    print(same(-9223372036854775808))
    print(same(9223372036854775808))
    print(same(-9223372036854775809))
    print(same(18446744073709551616))
    print(same(123456789012345678901234567890))
    print(same(-123456789012345678901234567890))
    print(same())
    print(large())
    # An `int` without being declared, as no int32 has the value.
    x = 10000000000  # tpyc: type(int) warning(/outside default int32 range/)
    print(x * x)
    print(2147483647 + 1)
    # As a float at once, not by way of an `int`.
    print(float(100000000000000000000))
    y: float = 10000000000
    print(y + 0.5)
    print(0.5 + 10000000000)
    print(1e22 + 9007199254740993)
