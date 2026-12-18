# A method filling a @dynamic slot that returns str / bytes returns what the
# slot does, so what a caller keeps never views a destroyed string.
from typing import Protocol
from tpy import String, StrView, dynamic, int32
from fixtures import churn
import part_other_slots
import part_str_slots


@dynamic
class Table(Protocol):
    def title(self) -> str: ...
    def __getitem__(self, i: int32) -> str: ...
    def __call__(self) -> str: ...


# `-> str` at a `-> str` slot.
class Row(Table):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> str:
        # `-> StrView` would be refused here, so only `-> String` is suggested.
        return self._name  # tpyc: warning(/'self._name'; use -> String to silence/)

    def __getitem__(self, i: int32) -> str:
        return self._name

    def __call__(self) -> str:
        return self._name


# `-> String` at a `-> str` slot.
class Page(Table):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> String:
        return self._name  # tpyc: ok

    def __getitem__(self, i: int32) -> String:
        return self._name

    def __call__(self) -> String:
        return self._name


# Conforms to `Table` without inheriting it, so it returns its own view.
class Loose:
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def title(self) -> StrView:
        return self._name

    def __getitem__(self, i: int32) -> StrView:
        return self._name

    def __call__(self) -> StrView:
        return self._name


def through_table(tag: str, t: Table) -> None:
    title = t.title()
    called = t.__call__()
    churn()
    print(tag, "slot:", title, called)


def test_str_slot() -> None:
    row = Row("row " + "r" * 40)
    title = row.title()
    item = row[0]
    called = row()
    keyed = {row.title(): 1, row[0]: 2}
    churn()
    print("str direct:", title, item, called)
    print("str key:", keyed)
    through_table("str", row)


def test_string_at_str_slot() -> None:
    page = Page("page " + "p" * 40)
    title = page.title()
    item = page[0]
    called = page()
    keyed = {page.title(): 1}
    churn()
    print("string direct:", title, item, called)
    print("string key:", keyed)
    through_table("string", page)


def test_structural() -> None:
    loose = Loose("loose " + "z" * 40)
    through_table("structural", loose)
    title: StrView = loose.title()  # tpyc: ok
    called = loose()
    churn()
    print("structural direct:", title, loose[0], called)


def main() -> None:
    test_str_slot()
    test_string_at_str_slot()
    test_structural()
    part_str_slots.main()
    part_other_slots.main()


main()
