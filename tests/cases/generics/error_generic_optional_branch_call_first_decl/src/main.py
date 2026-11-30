# A generic `V | None` local first declared in a branch from an Optional call
# result is refused, as the pointer local of a reference V refuses it: the
# slot it takes would be declared in the branch.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def branch[V](d: dict[str, V | None], k: str, c: bool) -> bool:
    if c:
        m: V | None = d.get(k, None)  # the refused first declaration  # tpyc: error(/decl\.opt_slot_source/)
        return m is None
    return True


def main() -> None:
    d: dict[str, P | None] = {"a": P(1)}
    print(branch(d, "a", True))


main()
