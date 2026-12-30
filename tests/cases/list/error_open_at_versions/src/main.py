# Valid Python refused (BUGS.md#versions-decide-open-argument-first): one
# version takes any list, another a list of one type, so the call decides the
# list -- else a later call could run the other version.
from typing import Sized
from tpy import dispatch, readonly


@dispatch
def f(x: readonly[Sized]) -> None:
    print("sized", len(x))


@dispatch
def f(x: readonly[list[int]]) -> None:
    print("ints", len(x))


def main() -> None:
    xs = [1]
    f(xs)
    xs.append(5000000000)  # tpyc: error(/'xs' holds int32 elements since line 20 \(an argument to 'f\(\)'\), and the literal 5000000000 counts as int; annotate its first binding: xs: list\[int\]/)
    f(xs)


main()
