# A readonly generic `V | None` local first declared in a branch from an
# Optional call result is refused, as the pointer local of a reference V
# refuses a readonly first declaration by any row but the call row, which a
# branch does not take.
from typing import Optional
from tpy import int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def branch[V](d: dict[str, Optional[readonly[V]]], k: str, c: bool) -> bool:
    if c:
        m = d.get(k, None)  # the refused first declaration  # tpyc: error(/decl\.opt_slot_const/)
        return m is None
    return True


def main() -> None:
    d: dict[str, Optional[readonly[P]]] = {"a": P(1)}
    print(branch(d, "a", True))


main()
