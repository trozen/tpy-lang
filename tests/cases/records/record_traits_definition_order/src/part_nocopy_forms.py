# Non-copyable only through a field whose class is defined later, at every
# record form: the generated C++ deletes the copy members of an aggregate, a
# subclass inheriting it, and a generic class, as for their reordered twins.
from __future__ import annotations

from tpy import nocopy


@nocopy
class Res:
    v: int


# An aggregate (no __init__) holding the later class.
class Agg:
    b: Later


# A subclass inheriting the aggregate: non-copyable through its base.
class SubAgg(Agg):
    pass


# A generic class holding the later class (in a list, as a generic class
# holding a later class by value fails the C++ build:
# BUGS.md#generic-class-holds-later-record-incomplete).
class Gen[T]:
    bs: list[Later]
    t: T


class Later:
    r: Res


def main() -> None:
    print("nocopy forms: declared")
