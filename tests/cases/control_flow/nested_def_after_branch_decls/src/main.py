# A nested def after a statement whose branches declare a local in front of it
# lowers; a rejected overload trial leaves the placement as it was.
from typing import Callable
from tpy import dispatch, int32

import part_frames
import part_trials

# trial: a module global named like `trial`'s loop variable.
trial_v: int32 = 99
# trial_if: a module global named like `trial_if`'s branch local.
trial_y: int32 = 99


def branch_then_unrelated_def(c: bool) -> None:
    if c:
        y = 1
    else:
        y = 2

    # The nested def does not touch `y`; the `if`'s predecl of `y` still lowers.
    def g() -> int:  # tpyc: ok
        return 7
    print("unrelated:", y, g())


def branch_then_capture(flag: bool) -> None:
    if flag:
        y = 1
    else:
        y = 2

    # The nested def captures `y`, which both arms bind first.
    def inner() -> int:  # tpyc: ok
        return y
    print("capture:", inner())
    y = 40
    print("capture:", inner(), y)


def branch_then_widen(c: bool) -> None:
    if c:
        y = 1
    else:
        y = 2

    def g() -> int:
        return 7
    # The later rebind widens `y`; the predecl ahead of the `if` takes that type.
    y = y + 3000000000  # tpyc: ok
    print("widen:", y, g())


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def try_arms_then_capture(c: bool) -> None:
    try:
        risky(c)
    except ValueError:
        y = 1
    else:
        y = 2

    # The nested def captures `y`, which the handler and the `else` bind first.
    def get() -> int:  # tpyc: ok
        return y
    print("try:", get())


def match_then_capture(k: int) -> None:
    match k:
        case 1:
            y = 10
        case _:
            y = 20

    # match: the nested def captures `y`, which every case binds first.
    def g() -> int:  # tpyc: ok
        return y
    print("match:", g())


class C:
    def m(self, c: bool) -> None:
        if c:
            y = 1
        else:
            y = 2

        # method: the same capture inside a method.
        def g() -> int:  # tpyc: ok
            return y
        print("method:", g())


class D:
    v: int

    def __init__(self, c: bool) -> None:
        if c:
            y = 1
        else:
            y = 2

        # ctor: the same capture inside a constructor.
        def g() -> int:  # tpyc: ok
            return y
        self.v = g()
        print("ctor:", self.v)


def nested_arms_then_def(k: int) -> None:
    if k == 0:
        y = 0
    else:
        if k == 1:
            y = 1
        else:
            y = 2
        print("nested_arms: inner", y)

    # nested_arms: a def after an `if` whose `else` binds `y` in each arm of
    # an inner `if`.
    def g() -> int:  # tpyc: ok
        return 7
    print("nested_arms:", y, g())


def list_capture(c: bool) -> None:
    if c:
        xs = [1]
    else:
        xs = [2, 3]

    # list_capture: the nested def appends to the list both arms bind; the
    # appends after it show through `xs` and `alias` alike.
    def add() -> None:  # tpyc: ok
        xs.append(9)
    add()
    alias = xs
    alias.append(5)
    add()
    print("list_capture:", xs, alias, len(xs))


@dispatch
def apply[U](fn: Callable[[str], U], tag: str) -> int32:
    return 40


@dispatch
def apply[U](fn: Callable[[int32], U], tag: int32) -> int32:
    return 20


def trial(xs: list[int32]) -> None:
    for trial_v in xs:
        pass
    # trial: the `str` overload's trial fails on the lambda; the loop still
    # binds its own local, not the module global.
    print("trial:", apply(lambda a: trial_v if isinstance(a, str) else a + 1, 7))  # tpyc: ok


def trial_if(c: bool) -> None:
    if c:
        trial_y = 1
    else:
        trial_y = 2
    # trial_if: the lambda of the `str` overload's failed trial reads the
    # `if`'s predeclared local, not the module global of the same name.
    print("trial_if:", apply(lambda a: trial_y if isinstance(a, str) else a + 1, 7), trial_y)  # tpyc: ok


def main() -> None:
    branch_then_unrelated_def(True)
    branch_then_capture(True)
    branch_then_capture(False)
    branch_then_widen(True)
    try_arms_then_capture(True)
    try_arms_then_capture(False)
    match_then_capture(1)
    match_then_capture(2)
    C().m(False)
    D(True)
    D(False)
    nested_arms_then_def(1)
    list_capture(True)
    list_capture(False)
    trial([1, 2, 3])
    trial_if(True)
    part_trials.main()
    part_frames.main()


main()
print("trial:", trial_v)
print("trial_if:", trial_y)
