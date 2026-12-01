# A `super()` call inside a comprehension whose loop variable is named `self` compiles and runs
# on the method's own receiver: the output pins TPy's current, known-wrong behavior
# (BUGS.md#super-receiver-typed-from-scope).
from tpy import int32


class A:
    def m(self) -> int:
        return 7


class B(A):
    # comprehension: `super().m()` is `this->A::m()` whatever `self` names in the loop
    def show(self, xs: list[int]) -> None:  # tpyc: mir(uncovered /call needs finalized known summary/)
        print("comprehension:", [super().m() for self in xs])


class L(list[int32]):
    pass


class M(L):
    # bodyless base method: the base part of the const receiver (`static_cast<const L&>`)
    def lens(self, xs: list[int32]) -> None:  # tpyc: mir(uncovered /unsupported expression/)
        print("bodyless:", [super().__len__() for self in xs])


def main() -> None:
    B().show([1, 2])
    M().lens([1, 2])


main()
