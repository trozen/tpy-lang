# A function's own name is the variable, whatever a star, the module or the
# builtins call by it.
from typing import Callable, Iterator
from own_named import *
from tpy import int32


def parameter(groups: dict[str, dict[str, int32]], row: list[list[int32]]) -> None:
    # `groups` is a starred alias and `row` a starred class of the module.
    groups["int"].clear()
    row[0].append(5)
    print("parameter:", groups, row)


def named_list(list: dict[str, dict[str, int32]], input: list[Callable[[int32], int32]]) -> None:
    list["int"].clear()
    print("parameter named list:", list, input[0](3))


def local() -> None:
    row = [[1], [2]]
    row[1].append(3)
    groups = {"int": {"a": 1}, "b": {"c": 2}}
    groups["int"].clear()
    print("local:", row, groups)


def loops(table: list[list[list[int32]]]) -> None:
    for row in table:
        row[0].append(6)
    print("loop:", table)
    popped = [row[0].pop() for row in table]
    print("comprehension:", popped, table)


def closure() -> None:
    row: list[list[int32]] = [[1]]
    groups: dict[str, dict[str, int32]] = {"int": {"a": 1}, "b": {"c": 2}}

    def change() -> None:
        row[0].append(7)
        groups["int"].clear()

    change()
    print("closure:", row, groups)


def called(row: list[Callable[[int32], int32]], groups: dict[str, Callable[[int32], int32]]) -> None:
    show: Callable[[list[Callable[[int32], int32]]], int32] = lambda row: row[0](1)
    print("called:", row[0](4), groups["int"](5), show(row))


class Table:
    def change(self, row: list[list[int32]]) -> None:
        groups = {"int": {"a": 1}, "b": {"c": 2}}
        row[0].append(8)
        groups["int"].clear()
        print("method:", row, groups)


def generator(row: list[list[int32]]) -> Iterator[int32]:
    row[0].append(9)
    yield row[0].pop(0)
    yield len(row[0])


def main() -> None:
    parameter({"int": {"a": 1}, "b": {"c": 2}}, [[1], [2]])
    named_list({"int": {"a": 1}, "b": {"c": 2}}, [inc])
    local()
    loops([[[1], [2]], [[3]]])
    closure()
    called([inc], {"int": inc})
    Table().change([[1], [2]])
    print("generator:", [n for n in generator([[1], [2]])])
    # The star's own class, in a function that binds no such name.
    print("not bound:", row[int32]().size(), row[int32].zero())
