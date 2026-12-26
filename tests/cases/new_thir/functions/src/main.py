# Functions of numbers: calls, a default, recursion, while, if.
from tpy import *


def add(a: int32, b: int32 = 3) -> int32:
    return a + b


def fib(n: int32) -> int32:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


def power(base: int32, times: int32) -> int32:
    result = 1
    while times > 0:
        result = result * base
        times -= 1
    return result


def in_range(low: int32, x: int32, high: int32) -> bool:
    return low <= x and x <= high


def main():
    print(add(4))
    print(add(4, 5))
    print(fib(15))
    print(power(-3, 5))
    print(in_range(1, 5, 9))
    print(in_range(1, 10, 9))
    print(add(1) == 4)
    print(add(1) != 4)
    print(-add(1) >= 0)


main()
