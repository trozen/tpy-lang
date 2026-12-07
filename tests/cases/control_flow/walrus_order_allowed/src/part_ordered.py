# More ordered positions: `assert` message, `match` guard and capture, `del`
# targets, a lambda after its capture's store, `for`, multi-target assignment.
from typing import Callable

from tpy import int32


def call(fn: Callable[[], int32]) -> int32:
    return fn()


def main() -> None:
    # Bound first: BUGS.md#walrus-match-subject-assert-message-refused.
    msg = "old"
    try:
        # The failing test stores `msg`; the message reads the new value.
        assert (msg := "new") == "old", msg  # tpyc: ok
    except AssertionError as e:
        print("assert message:", str(e))
    # Bound first: BUGS.md#walrus-match-subject-assert-message-refused.
    n = 0
    match (n := 2):  # tpyc: ok
        # The guard reads the subject's walrus.
        case 2 if n == 2:  # tpyc: ok
            print("match guard:", n)
        case _:
            print("match guard: other", n)
    # Annotated: BUGS.md#del-item-array-literal-local.
    a: list[int32] = [10, 20, 30]
    i = 1
    # `del` targets run left to right.
    del a[(i := 0)], a[i]  # tpyc: ok
    print("del:", a, i)
    # The ternary's arm creates the lambda after its test stored `k`.
    r = call(lambda: k * 2) if (k := 4) > 0 else 0  # tpyc: ok
    print("lambda:", r)
    j = 0
    # The iterable runs before the loop binds `j`.
    for j in range(j := 3):  # tpyc: ok
        print("for:", j)
    s = 0
    match (s := 2) + 1:  # tpyc: ok
        # The capture binds after the subject's walrus.
        case s:
            print("match capture:", s)
    x = 0
    # The value, with its walrus, runs before both targets bind.
    x = y = (x := 5) + 1  # tpyc: ok
    print("multi-target:", x, y)
