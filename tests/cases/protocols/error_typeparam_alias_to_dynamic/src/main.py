# A recursive alias whose variant holds a type parameter (`Tree[T]`, which
# reaches itself again through `Branch`) is refused at a @dynamic slot like a bare `T` (docs/LANGUAGE_FEATURES.md "not
# erased to a `@dynamic` protocol"; TODO.md "Erase a static-protocol or
# generic value to a @dynamic slot").
from typing import Protocol

from tpy import ValueType, dynamic

type Branch[T] = T | list[Branch[T]]
type Tree[T] = T | Branch[Tree[T] | None]


@dynamic
class Tag(Protocol):
    pass


class Checker[T: ValueType]:
    def check(self, s: Tree[T]) -> bool:
        # The subject: CPython binds the bool and prints True.
        tagged: Tag = s  # tpyc: error(/'s' \(type parameter 'Tree\[T\]'\) cannot be bound as @dynamic 'Tag': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)
        return isinstance(tagged, bool)


def main() -> None:
    s: Tree[bool] = True
    print(Checker[bool]().check(s))


main()
