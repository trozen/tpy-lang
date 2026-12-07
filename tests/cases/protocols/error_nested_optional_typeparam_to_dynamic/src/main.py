# A type-parameter value under nested wrappers (`Own[T | None] | None`) is
# refused at a @dynamic slot like a bare `T` (docs/LANGUAGE_FEATURES.md "not
# erased to a `@dynamic` protocol"; TODO.md "Erase a static-protocol or
# generic value to a @dynamic slot").
from typing import Protocol

from tpy import Own, dynamic, int32, readonly


@dynamic
class Tag(Protocol):
    pass


def is_i32(d: readonly[Tag]) -> bool:
    return isinstance(d, int32)


def check[T](s: Own[T | None] | None, witness: T) -> bool:
    # The subject: CPython passes the int32 on and prints True.
    return is_i32(s)  # tpyc: error(/'s' \(type parameter 'Own\[T \| None\] \| None'\) cannot be passed as @dynamic 'Tag': a static-protocol or type-parameter value is not converted to a @dynamic protocol yet$/)


def main() -> None:
    print(check(int32(1), int32(2)))


main()
