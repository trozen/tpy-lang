# Two `@dispatch` variants that differ only in a parameter's own access are
# one signature: `p: readonly[P]` declares what `@readonly` makes of `p: P`.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from tpy import dispatch, readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@dispatch
def show(p: readonly[P]) -> int32:
    return p.n


@dispatch
def show(p: P) -> int32:  # tpyc: error(/@dispatch variants of 'show' have identical parameter types \(P\)/)
    p.n += 1
    return p.n


def main() -> None:
    print(show(P(1)))


main()
