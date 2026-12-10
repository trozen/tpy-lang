# An owning callee at an `Fn` whose `Rec | None` result is a borrow is
# refused, naming the owning spelling `Own[Rec | None]`.
# Rule: docs/LANGUAGE_FEATURES.md "A callable's return reads as a `def`'s".
from tpy import Fn, Own, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def mk(r: Rec) -> Own[Rec | None]:
    return Rec(r.n + 1)


def find(f: Fn[[Rec], Rec | None], a: Rec) -> None:
    r = f(a)
    if r is not None:
        r.n = 99


def main() -> None:
    # The subject: `mk` builds a new Rec where the Fn lends one.
    find(mk, Rec(5))  # tpyc: error(/'mk' cannot be passed as Fn\[\[Rec\], Rec \| None\].*Own\[Rec \| None\]/)


main()
