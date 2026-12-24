# A readonly @nocopy element cannot be copied out of its tuple into a mutable
# per-element Own slot; its copyable twin copies with a warning
# (tuple_per_element_own_name_copy_warn).
from tpy import Own, int32, nocopy, readonly


@nocopy
class Box:
    val: int32

    def __init__(self, v: int32) -> None:
        self.val = v


def frozen() -> tuple[Own[readonly[Box]], int32]:
    return Box(9), 2


def sink(p: tuple[Own[Box], int32]) -> int32:
    return p[0].val


def main() -> None:
    pair = frozen()
    print(sink(pair))  # tpyc: error(/non-copyable type 'tuple.*' cannot be copied into 'p'/)
    print(pair[0].val)


main()
