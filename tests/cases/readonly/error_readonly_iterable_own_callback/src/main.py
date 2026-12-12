# A callback taking `Own[Tag]` is refused at the readonly element position of
# a `@readonly` function iterating its `Iterable[T]` parameter. The rule: a
# readonly element cannot be handed to an `Own[...]` parameter, as a readonly
# value passes to no mutable parameter (docs/READONLY_DESIGN.md "Core rules";
# a callable's parameter takes `T` into `readonly[T]`, not the reverse:
# docs/LANGUAGE_FEATURES.md "`Callable` -> `Fn` implicit coercion"). The
# explicit `readonly[Iterable[T]]` twin is refused with the same message.
from typing import Iterable
from tpy import readonly, int32, Fn, Own


class Tag:
    def __init__(self, v: int32) -> None:
        self.v = v


# Reads only; the `Own[...]` parameter is what makes the iterable an owning
# element slot.
def keep(t: Own[Tag]) -> int32:  # tpyc: warning(/never consumed/)
    return t.v


@readonly
def total_ro[T](f: Fn[[readonly[T]], int32], xs: Iterable[T]) -> int32:
    n = 0
    for x in xs:
        n += f(x)
    return n


def main() -> None:
    tags = [Tag(1), Tag(2)]
    # The owning callback at the iterable's readonly elements.
    print(total_ro(keep, tags))  # tpyc: error(/'keep' cannot be passed as Fn\[\[readonly\[Own\[Tag\]\]\], int32\]/)


main()
