# What is saved before the rest of a statement is needed for its one operand, so what takes that
# one over takes the saved one over. `main` does the same with variables of the module.
from tpy import *


def two_sums(a: str, b: str, c: str, d: str) -> str:
    # The left sum is made before the right one runs.
    return (a + b) + (c + d)


def three_sums(a: bytes, b: bytes) -> bytes:
    return (a + b) + (b + a) + (a + a)


def for_a_reader(a: str) -> str:
    t = a + "."
    # The right side reads what is handed over: it is saved, and lent, as `+` only reads it.
    t = t + (t + "!")
    return t


def saved():
    print("saved")
    print(two_sums("the first, ", "the second, ", "the third, ", "the fourth"))
    print(three_sums(b"some bytes, ", b"other bytes, "))
    print(for_a_reader("a text of some length"))
