# isinstance() of a scalar that conforms to the parameter's static protocol is
# refused: an int32 argument is one, another conformer is not
# (BUGS.md#isinstance-generic-subject-dispatcher). (A scalar that conforms to
# no instantiation still folds; isinstance_protocol.)
from typing import Protocol

from tpy import int32


class HasAdd(Protocol):
    def __add__(self, other: int32) -> int32: ...


def kind(x: HasAdd) -> str:
    # The subject: CPython answers "int32" for an int32 argument.
    if isinstance(x, int32):  # tpyc: error(/isinstance\(\) on 'x' of protocol type 'HasAdd' against 'int32' is not supported/)
        return "int32"
    return "other"


def main() -> None:
    print(kind(int32(5)))  # an int32 object under CPython too


main()
