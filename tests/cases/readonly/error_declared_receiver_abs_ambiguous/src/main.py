# abs() over a `@dispatch` `__abs__` set whose variants tie on `__abs__()` is
# refused as ambiguous, as the explicit `v.__abs__()` is.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import dispatch, int32, readonly


class Vec:
    def __init__(self) -> None:
        pass

    @dispatch
    @readonly
    def __abs__(self, n: int32 = 1) -> int32:
        return n

    @dispatch
    @readonly
    def __abs__(self, s: str = "b") -> int32:
        return len(s)


def measure(v: readonly[Vec]) -> int32:
    return abs(v)  # tpyc: error(/Ambiguous overload for '__abs__'/)


print(measure(Vec()))
