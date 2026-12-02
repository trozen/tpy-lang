# A function named at a callback slot that filter / map hand the elements
# of a list of `F | None` is refused: the elements arrive as the list holds
# them, which its `F | None` parameter does not take
# (BUGS.md#callback-formal-storage-element-form).
from tpy import int32


class F:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def is_some(x: F | None) -> bool:
    return x is not None


def main() -> None:
    xs: list[F | None] = [F(0), None]
    # the named function at filter's callback slot
    print(len(list(filter(is_some, xs))))  # tpyc: error(/passing function 'is_some' to 'filter' is not supported yet/)


main()
