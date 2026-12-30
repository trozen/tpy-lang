# `*xs` hands its container on as it is, so no element can be converted: an
# Optional number that needs it is refused, as a plain one is.
from tpy import int32


def pack(*vs: int | None) -> None:
    print(len(vs))


def f(xs: list[int32 | None]) -> None:
    pack(*xs)  # tpyc: error(/element type 'int32 \| None' needs a conversion to 'int \| None'/)


def main() -> None:
    f([1, None])


main()
