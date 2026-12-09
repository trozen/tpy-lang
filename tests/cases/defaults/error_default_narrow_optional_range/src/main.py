# A constant default narrowed into an optional fixed-width slot is checked
# against the optional's payload: 200 is out of int8's range, so it is
# refused. Pins the refusal; its text is the constant-expression one, not
# the range (BUGS.md#default-read-out-of-range-message).
from typing import Final
from tpy import int8, int64

KN: Final[int64] = 200


def f(x: int8 | None = KN) -> bool:  # tpyc: error(/must be a constant expression/)
    return x is None


def main() -> None:
    print(f())


main()
