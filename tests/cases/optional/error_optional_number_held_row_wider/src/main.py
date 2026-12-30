# A row of a named list of lists is built already, so no list of `int64 | None`; one written
# in the call converts (docs/LANGUAGE_FEATURES.md "Implicit widening").
from tpy import int32, int64


def count(v: list[int64 | None]) -> None:
    print(len(v))


def f(p: int32 | None) -> None:
    count([p])
    xss = [[p]]
    count(xss[0])  # tpyc: error(/Type mismatch in argument 'v': expected int64 \| None, got int32 \| None/)


def main() -> None:
    f(7)


main()
