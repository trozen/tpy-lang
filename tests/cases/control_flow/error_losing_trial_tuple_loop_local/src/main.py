# A losing overload trial over a tuple local a loop body binds first leaves
# the loop refused (BUGS.md#losing-trial-tuple-loop-local-refused).
from typing import Callable
from tpy import dispatch, int32


@dispatch
def pick[R](f: Callable[[int32], R], x: str) -> R:
    return f(1)


@dispatch
def pick[R](f: Callable[[str], R], x: int32) -> R:
    return f("a")


def main() -> None:
    local = [1]
    # The loop declaring `y` ahead of it is the one refused.
    for i in [1, 2, 3]:  # tpyc: error(/hoist\.borrow_tuple/)
        y = (local, i)
    r = pick(lambda a: y[1] if isinstance(a, int32) else 0, 1)
    print(r)


main()
