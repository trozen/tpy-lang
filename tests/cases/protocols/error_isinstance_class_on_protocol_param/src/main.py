# isinstance() of a class on a static-protocol parameter: the argument may or
# may not be one, and the body serves every argument type, so it is refused
# (BUGS.md#isinstance-generic-subject-dispatcher).
from typing import Protocol

from tpy import int32


class Shape(Protocol):
    def __len__(self) -> int32: ...


def kind(s: Shape) -> str:
    # The subject: CPython answers "list" for a list argument.
    if isinstance(s, list):  # tpyc: error(/isinstance\(\) on 's' of protocol type 'Shape' against 'list' is not supported/)
        return "list"
    return "other"


def main() -> None:
    print(kind([1, 2]))


main()
