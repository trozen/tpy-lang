# A quotient of two `int` that is too large for a float. The divisor is known not to be 0, and
# what stands to the right of the division still does not run any more.
from tpy import *


def say(x: float) -> float:
    print(x)
    return x


def two(a: float, b: float) -> float:
    return a + b


def f(n: int) -> float:
    return two(n / 3, say(1.0))


def main():
    n: int = 1
    for i in range(32):
        n *= 10000000000
    # The number itself is no problem.
    print(n // 3 % 1000)
    print(f(5))
    print(f(n))


main()
