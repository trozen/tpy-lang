# Formatting that may run user code keeps its body unanalyzed: a record or an
# enum, as an argument or anywhere inside the container.
from enum import Enum

from tpy import int32


class Plain:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Shown:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __repr__(self) -> str:
        return "Shown"


class Color(Enum):
    RED = 1


# plain_list: a record without dunders (a free `__repr__` could still format it)
def plain_list(ps: list[Plain], show: bool) -> None:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    if show:
        print(ps)  # an object address: never run
    print("plain_list:", len(ps))


# shown_list: a record whose `__repr__` runs user code
def shown_list(ps: list[Shown]) -> None:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    print("shown_list:", ps)


# enum_list: an enum inside a container
def enum_list(cs: list[Color], show: bool) -> None:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    if show:
        print(cs)
    print("enum_list:", len(cs))


# record_arg: a record as the argument itself
def record_arg(p: Shown) -> None:  # tpyc: mir(uncovered /print argument needs a scalar leaf/)
    print("record_arg:", p)


# nested_record: a record two levels down, inside a tuple inside the list
def nested_record(ps: list[tuple[int32, Shown]]) -> None:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    print("nested_record:", ps)


# repr_method: a container's `__repr__` over records
def repr_method(ps: list[Shown]) -> str:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    return ps.__repr__()


# str_call: `str()` of a container of records
def str_call(ps: list[Shown]) -> str:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    return str(ps)


# repr_call: `repr()` of a container of records
def repr_call(ps: list[Shown]) -> str:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    return repr(ps)


# optional_list: an Optional element is not shown to format as data
def optional_list(xs: list[int32 | None]) -> None:  # tpyc: mir(uncovered /formatting not shown to run only runtime code/)
    print("optional_list:", xs)


def main() -> None:
    plain_list([Plain(1)], False)
    shown_list([Shown(2)])
    enum_list([Color.RED], False)
    record_arg(Shown(3))
    nested_record([(1, Shown(6))])
    print("repr_method:", repr_method([Shown(4)]))
    print("str_call:", str_call([Shown(5)]))
    print("repr_call:", repr_call([Shown(7)]))
    optional_list([1, None])
