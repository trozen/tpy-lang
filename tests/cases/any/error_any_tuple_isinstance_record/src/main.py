# A tuple-form isinstance with a record member on an `Any` is refused at
# lowering (BUGS.md#any-tuple-isinstance-record-member-refused).
from typing import Any


class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class B:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def records(x: Any) -> str:
    if isinstance(x, (A, B)):  # tpyc: error(/not yet supported by C\+\+ code generation \(stmt.if:if.any_narrow_shape\)/)
        return "record"
    return "other"


def main() -> None:
    print(records(A(1)), records(B(2)), records(3))


main()
