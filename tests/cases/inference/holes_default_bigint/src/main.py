# Under `default_int` BigInt a deduced `Final` and a `_` filled from an int
# literal take BigInt, as the unannotated binding of the literal does.
from __future__ import annotations

from typing import Final

# A module Final deduced from a literal.
K: Final = 5  # tpyc: type(int)


class A:
    # A field `_` and a class Final deduced from a literal (their types
    # are asserted through the locals reading them below).
    n: _ = 5
    c: Final = 6


def calc() -> None:
    # A local `list[_]` filled from a list of literals.
    v: list[_] = [7]  # tpyc: type(/list\[int\]/)
    f: _ = A().n  # tpyc: type(int)
    c: _ = A.c  # tpyc: type(int)
    print("bigint:", v[0], f, c, K)


calc()
