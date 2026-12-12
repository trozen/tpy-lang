# A protocol inheriting `ValueType` is no value bound for a plain stub: a
# reference class satisfies it, and the `readonly[T]` implementation's
# `bump()` would write the caller's object. Refuses valid Python:
# BUGS.md#overload-impl-readonly-unchecked.
from typing import Protocol, overload
from tpy import ValueType, int32, readonly


class CounterValue(ValueType, Protocol):
    def bump(self) -> None: ...


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> None:
        self.n += 1


@overload
def run[T: CounterValue](x: T) -> int32: ...  # tpyc: error(/stub parameter 'x' is not readonly, but the implementation declares it readonly/)
@overload
def run[T: CounterValue](x: T, k: int32) -> int32: ...
def run[T: CounterValue](x: readonly[T], k: int32 = 0) -> int32:
    x.bump()
    return k


def main() -> None:
    c = Counter()
    print(run(c), c.n)


main()
