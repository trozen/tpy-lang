# A `-> StrView` method filling a @dynamic `-> str` slot is rejected per
# docs/LANGUAGE_FEATURES.md "A str / bytes result must match the slot": its
# callers get the slot's copy, not a view of the field.
from typing import Protocol
from tpy import StrView, dynamic, int32


@dynamic
class Table(Protocol):
    def __getitem__(self, i: int32) -> str: ...


class Row(Table):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def __getitem__(self, i: int32) -> StrView:  # tpyc: error(/^'Row.__getitem__' returns 'StrView', but 'Table.__getitem__' returns 'str': the caller gets a copy, not a view -- write '-> str' or '-> String'$/)
        return self._name


def main() -> None:
    row = Row("a name long enough to live on the heap")
    print(row[0])


main()
