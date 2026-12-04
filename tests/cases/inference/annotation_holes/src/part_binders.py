# A module binding `_` to no type (a discard) leaves `_` a hole;
# a type parameter shadows an import of the same name in a nested def; a
# class constant of another module fills a field with its written type.
from typing import Final as T

from part_twins import Other


# A discard: `_` names a value, not a type.
_ = len("abc")


def holed() -> int:
    xs: list[_] = [1, 2]  # tpyc: type(/list\[int32\]/)
    xs.append(3)
    return len(xs)


# The enclosing `T` is the inner def's, not the `Final` imported as `T`.
def outer[T](xs: list[T]) -> int:
    def inner(k: list[T]) -> int:
        return len(k)
    return inner(xs)


class Remote:
    # Cross-module, as `s: str = Other.S`.
    s: _ = Other.S  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    r = Remote()
    r.s += "~"
    print("binders:", holed(), outer([1, 2]), r.s)
