# A `for` over `d.get(k, [])` stays refused: the result borrows the dict's
# list (a write through the loop variable reaches `d` in CPython), and an
# owning capture would iterate a copy of it
# (BUGS.md#builtin-ref-result-loop-source-rejects).
from tpy import int32


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    d: dict[str, list[Rec]] = {"a": [Rec(1), Rec(2)]}
    for r in d.get("a", []):  # tpyc: error(/method.ret_type/)
        r.n += 7
    print("get:", d["a"][0].n)


main()
