# An operator turns an `int` into a float when both of its operands are there: what the right one
# prints is out before no float is found for the left one.
from tpy import *


def say(x: float) -> float:
    print("say", x)
    return x


def nested(n: int, x: float) -> float:
    return x * (n - x * say(2.0))


def main() -> None:
    x = nested(3, 0.5)
    print("nested", x)
    big: int = 1
    for i in range(400):
        big *= 10
    x = nested(big, 0.5)
    print("never", x)


main()
