# A union holding a type parameter (`Send[T] | float`, a wrapper inside the
# member) is refused at a @dynamic slot like a bare `T` (docs/LANGUAGE_FEATURES.md "not
# erased to a `@dynamic` protocol"; TODO.md "Erase a static-protocol or
# generic value to a @dynamic slot").
from typing import Protocol

from tpy import Send, ValueType, dynamic


@dynamic
class Tag(Protocol):
    pass


class Checker[T: ValueType]:
    def check(self, s: Send[T] | float) -> bool:
        # The subject: CPython binds the bool and prints True.
        tagged: Tag = s  # tpyc: error(/'s' \(type parameter 'Send\[T\] \| float'\) cannot be bound as @dynamic 'Tag': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)
        return isinstance(tagged, bool)


def main() -> None:
    print(Checker[bool]().check(True))


main()
