# A local bound from a user `__getitem__` declared to return
# `Own[Rec | None]` is refused with a diagnostic, not a C++ build error
# (BUGS.md#getitem-own-optional-local-refused).
from tpy import Own


class Rec:
    def __init__(self, n: int) -> None:
        self.n = n


class C:
    k: int

    def __init__(self) -> None:
        self.k = 3

    def __getitem__(self, i: int) -> Own[Rec | None]:
        if i > 0:
            return Rec(i + self.k)
        return None


def main() -> None:
    c = C()
    hi = c[2]  # tpyc: error(/decl\.opt_slot_source/)
    if hi is not None:
        print(hi.n)


main()
