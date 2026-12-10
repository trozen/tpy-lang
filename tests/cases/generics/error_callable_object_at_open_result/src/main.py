# A callable object at a `Callable[[T], T | None]` may return its own state,
# which the open result's borrow cannot point into.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from typing import Callable
from tpy import int32, copy


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


class Keeper[T]:
    saved: T

    def __init__(self, x: T) -> None:
        self.saved = copy(x)

    def __call__(self, _x: T) -> T | None:
        return self.saved


class Caller[T]:
    def run(self, f: Callable[[T], T | None], x: T) -> T | None:
        return f(x)


def keep[T](x: T) -> T | None:
    k = Keeper[T](x)
    c = Caller[T]()
    # The subject: the object's result is its own `saved`.
    return c.run(k, x)  # tpyc: error(/'Keeper\[T\]' cannot be passed as Callable\[\[T\], T \| None\] in argument 'f': it is an object/)


def main() -> None:
    print(keep(Rec(99)) is not None)


main()
