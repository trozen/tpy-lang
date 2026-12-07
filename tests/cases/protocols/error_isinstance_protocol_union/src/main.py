# isinstance() of a class on a parameter typed by a union of static protocols:
# the argument may or may not be one, and the body serves every argument
# type, so it is refused as on a single protocol
# (BUGS.md#isinstance-generic-subject-dispatcher).
from typing import Protocol

from tpy import int32


class Sized32(Protocol):
    def __len__(self) -> int32: ...


class Named(Protocol):
    def name(self) -> str: ...


def kind(s: Sized32 | Named) -> str:
    # The subject: CPython answers "list" for a list argument.
    if isinstance(s, list):  # tpyc: error(/isinstance\(\) on 's' of protocol type '.*' against 'list' is not supported/)
        return "list"
    return "other"


def main() -> None:
    print(kind([1, 2]))


main()
