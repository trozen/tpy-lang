# The value exemption is judged at the stub: a stub `T: Bump` admits a
# reference argument, so its plain `x` is refused under an implementation
# whose own `T: ValueType` parameter is `readonly[T]`.
# Refuses valid Python: BUGS.md#overload-impl-readonly-unchecked.
from typing import Protocol, overload
from tpy import readonly, int32, ValueType


class Bump(Protocol):
    def bump(self) -> None: ...


class C:
    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> None:
        self.n += 1


@overload
def f[T: Bump](x: T) -> int32: ...  # tpyc: error(/stub parameter 'x' is not readonly, but the implementation declares it readonly/)
@overload
def f[T: Bump](x: T, k: int32) -> int32: ...
def f[T: ValueType](x: readonly[T], k: int32 = 0) -> int32:
    return k


def main() -> None:
    c = C()
    print(f(c), f(c, 1), c.n)


main()
