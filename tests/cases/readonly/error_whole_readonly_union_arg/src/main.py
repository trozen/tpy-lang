# A readonly `P | int32` lands at a @readonly callee's `P | int32`
# parameter; the literal `2` lent to that union's borrow form does not
# lower, as at the spelled `readonly[P | int32]` twin
# (BUGS.md#ptr-union-literal-arg-as-const).
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def size(x: P | int32) -> int32:
    if isinstance(x, P):
        return x.w
    return x


@readonly
def report(x: P | int32) -> int32:
    return size(x)


def main() -> None:
    print(report(P(1)), report(2))  # tpyc: error(/not yet supported by C\+\+ code generation \(stmt.expr_stmt:arg.borrow_source\)/)


main()
