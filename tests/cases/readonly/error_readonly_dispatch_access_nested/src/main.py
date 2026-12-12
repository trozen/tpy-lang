# An Optional payload's access is the parameter's own access, under an outer
# `readonly[...]` too: `readonly[readonly[P] | None]` declares `P | None`.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from tpy import dispatch, readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@dispatch
def f(x: readonly[readonly[P] | None]) -> int32:
    return 3


@dispatch
def f(x: P | None) -> int32:  # tpyc: error(/@dispatch variants of 'f' have identical parameter types \(P \| None\)/)
    return 4


def main() -> None:
    print(f(None))


main()
