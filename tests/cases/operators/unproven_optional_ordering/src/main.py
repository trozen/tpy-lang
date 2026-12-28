# An UNPROVEN value-Optional on the left of a mixed-sign ordering comparison:
# the operand unwraps through its runtime check and `::std::cmp_*` compares
# that inner value. The line also draws the optional-access warning.
from tpy import int64, uint32


def f(a: int64 | None, b: uint32) -> bool:
    # `a` is never proven non-None before the ordering test.
    return a < b  # tpyc: warning(/Potential None access/)


def main() -> None:
    print(f(3, 5), f(-1, 5))


main()
