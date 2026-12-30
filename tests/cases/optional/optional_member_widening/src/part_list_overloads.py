# A list, tuple or dict of Optional numbers at a @dispatch set: one written in the
# call converts and the nearer variant wins; one already built keeps its own type.
from typing import Iterable
from tpy import dispatch, int8, int16, int32, int64


@dispatch
def listed(xs: list[int32 | None]) -> str:
    return "int32"
@dispatch
def listed(xs: list[int64 | None]) -> str:
    return "int64"


@dispatch
def one_list(xs: list[int64 | None]) -> str:
    return "int64"
@dispatch
def one_list(xs: str) -> str:
    return "str"


# both variants widen
@dispatch
def nearer(xs: list[int16 | None]) -> str:
    return "int16"
@dispatch
def nearer(xs: list[int | None]) -> str:
    return "int"


@dispatch
def maybe(xs: list[int32 | None] | None) -> str:
    return "int32"
@dispatch
def maybe(xs: list[int64 | None] | None) -> str:
    return "int64"


@dispatch
def pairs(xs: list[tuple[int32 | None, str]]) -> str:
    return "int32"
@dispatch
def pairs(xs: list[tuple[int64 | None, str]]) -> str:
    return "int64"


@dispatch
def values(d: dict[str, int32 | None]) -> str:
    return "int32"
@dispatch
def values(d: dict[str, int64 | None]) -> str:
    return "int64"


def maybe_rows(xs: list[list[int64 | None]] | None) -> int32:
    return 0 if xs is None else len(xs)


def written(p: int32 | None, n: int8 | None) -> None:
    print("written", listed([p]), one_list([p]), nearer([n]))  # tpyc: ok
    print("written", maybe([p]), pairs([(p, "a")]), values({"a": p}))  # tpyc: ok
    print("written", maybe_rows([[p], [p]]))  # tpyc: ok


# a built list converts at no variant, so the other one takes it, as for a list
# of plain numbers
@dispatch
def built(xs: Iterable[int8 | None], ys: list[int64]) -> str:
    return "iterable int8"
@dispatch
def built(xs: list[int16 | None], ys: list[int8]) -> str:
    return "list int16"


@dispatch
def built_plain(xs: Iterable[int8], ys: list[int64]) -> str:
    return "iterable int8"
@dispatch
def built_plain(xs: list[int16], ys: list[int8]) -> str:
    return "list int16"


@dispatch
def built_rows(xs: list[list[int8 | None]], ys: list[int64]) -> str:
    return "int8 rows"
@dispatch
def built_rows(xs: list[list[int16 | None]], ys: list[int8]) -> str:
    return "int16 rows"


@dispatch
def built_deep(xs: list[tuple[list[int8 | None], str]], ys: list[int64]) -> str:
    return "int8 tuples"
@dispatch
def built_deep(xs: list[tuple[list[int16 | None], str]], ys: list[int8]) -> str:
    return "int16 tuples"


# the same two variants for a list written in the call
@dispatch
def fresh(xs: list[int16 | None], ys: list[int8]) -> str:
    return "list int16"
@dispatch
def fresh(xs: Iterable[int8 | None], ys: list[int64]) -> str:
    return "iterable int8"


def held(p: int8 | None, k: int8, n: int8) -> None:
    xs = [p]
    rows = [[p]]
    ks = [k]
    krows = [[k]]
    deep = [[[p]]]
    print("held", built(rows[0], [n]), built_plain(krows[0], [n]))  # tpyc: ok
    print("held", built(xs, [n]), built_plain(ks, [n]))  # tpyc: ok
    print("held", built_rows(deep[0], [n]))  # tpyc: ok
    trows = [[([p], "a")]]
    for row in trows:
        print("held", built_deep(row, [n]))  # tpyc: ok
    print("fresh", fresh([p], [n]))  # tpyc: ok


def main() -> None:
    written(1, 2)
    written(None, None)
    held(7, 7, 1)
