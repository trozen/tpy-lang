# A generic `V | None` local first declared from `copy(x)` is refused, as the
# pointer local of master's generic form and its `P | None` twin refuse it
# (BUGS.md#optional-copy-first-decl-refused).
from tpy import copy, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def first[V](x: V) -> bool:
    m: V | None = copy(x)  # the refused first declaration  # tpyc: error(/decl\.opt_slot_source/)
    return m is not None


def main() -> None:
    print(first(P(3)))


main()
