# An `int32 | None` is refused at `float | None`, though the plain `int32` is taken
# at `float` (BUGS.md#optional-int-at-optional-float-refused).
from tpy import int32


def half_plain(v: float) -> None:
    print(v * 0.5)


def half(v: float | None) -> None:
    print("none" if v is None else str(v * 0.5))


def f(n: int32, p: int32 | None) -> None:
    half_plain(n)
    half(p)  # tpyc: error(/Type mismatch in argument 'v': expected float \| None, got int32 \| None/)


def main() -> None:
    f(7, 7)


main()
