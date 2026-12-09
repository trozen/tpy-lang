# A field default at an `int8 | None` slot lands in the int8 member: 200 is
# out of its range.
from tpy import int8, int32


class F:
    x: int8 | None = int32(200)  # tpyc: error(/Integer literal 200 is outside int8 range/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(F().x)


main()
