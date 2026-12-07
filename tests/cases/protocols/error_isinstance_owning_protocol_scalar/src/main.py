# isinstance() of a scalar on a parameter of a protocol with an owning type
# argument is refused when the scalar conforms as an argument meets that slot
# (BUGS.md#isinstance-generic-subject-dispatcher).
from typing import Protocol

from tpy import Own


class EqTo[T](Protocol):
    def __eq__(self, value: T) -> bool: ...


def kind(s: EqTo[Own[bool]]) -> str:
    # The subject: CPython answers "bool" for a bool argument.
    if isinstance(s, bool):  # tpyc: error(/isinstance\(\) on 's' of protocol type 'EqTo\[Own\[bool\]\]' against 'bool' is not supported/)
        return "bool"
    return "other"


def main() -> None:
    print(kind(True))


main()
