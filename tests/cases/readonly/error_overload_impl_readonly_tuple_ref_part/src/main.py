# A plain stub `tuple[ValueType, P]` holds a reference part, so it is refused
# under a readonly implementation (the `ValueType` part alone is exempt).
# Refuses valid Python: BUGS.md#overload-impl-readonly-unchecked.
from typing import overload
from tpy import ValueType, int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Pt(ValueType):
    def __init__(self, x: int32) -> None:
        self.x = x


@overload
def run(x: tuple[ValueType, P]) -> int32: ...  # tpyc: error(/stub parameter 'x' is not readonly, but the implementation declares it readonly/)
@overload
def run(x: tuple[ValueType, P], k: int32) -> int32: ...
@readonly
def run(x: tuple[ValueType, P], k: int32 = 0) -> int32:
    return x[1].n + k


def main() -> None:
    print(run((Pt(4), P(5))), run((Pt(4), P(5)), 1))


main()
