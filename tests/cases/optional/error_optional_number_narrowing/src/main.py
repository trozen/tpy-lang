# The plain `int32` at `int8` is checked at run time, an Optional one is refused
# (BUGS.md#optional-number-narrowing-refused).
from tpy import int8, int32


def small(v: int8 | None) -> None:
    print(v is None)


def f(p: int32 | None) -> None:
    small(p)  # tpyc: error(/Type mismatch in argument 'v': expected int8 \| None, got int32 \| None/)


def main() -> None:
    f(1)


main()
