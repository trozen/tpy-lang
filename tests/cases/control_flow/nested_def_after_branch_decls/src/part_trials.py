# A rejected overload trial abandons a comprehension whose loop is still
# pending: the loop copies as an unplaced body's loop does.
from typing import Callable
from tpy import dispatch, int32


def need_str(s: str) -> int32:
    return len(s)


@dispatch
def pick[R](f: Callable[[list[int32]], R], x: str) -> R:
    return f([1])


@dispatch
def pick[R](f: Callable[[str], R], x: int32) -> R:
    return f("a")


def leftover() -> None:
    # leftover: the `list` overload's trial abandons a generator expression
    # whose inner comprehension loop is still pending.
    r = pick(  # tpyc: ok
        lambda xs: (
            need_str([x for x in xs if (xs.clear() or True)][0])
            for _ in [1]
        ) if isinstance(xs, list) else 0,
        1,
    )
    print("leftover:", r)


def leftover_list() -> None:
    # leftover_list: the same with a bare list comprehension, no generator
    # expression around it.
    r = pick(lambda xs: need_str([x for x in xs if (xs.clear() or True)][0]) if isinstance(xs, list) else 0, 1)  # tpyc: ok
    print("leftover_list:", r)


def main() -> None:
    leftover()
    leftover_list()
