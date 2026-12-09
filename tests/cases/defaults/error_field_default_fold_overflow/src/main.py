# A folded value lands in the slot only within its range: `-int8(-128)` is
# 128, which no int8 holds.
from tpy import int8


class R:
    d: int8 = -int8(-128)  # tpyc: error(/128/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(R().d)


main()
