# `p = (a, b)` where @nocopy locals are NOT at last use binds them by reference
# (tuple<Handle*, Handle*>): the tuple copies nothing, and a write through it
# reaches the locals. (At last use the locals auto-MOVE into a value tuple
# instead -- see tuple_nocopy_move_local; storing the tuple is refused -- see
# error_tuple_nocopy_stored.)
from tpy import nocopy, int32


@nocopy
class Handle:
    fd: int32

    def __init__(self, fd: int32) -> None:
        self.fd = fd


def main() -> None:
    a = Handle(1)
    b = Handle(2)
    p = (a, b)  # tpyc: ok
    p[0].fd = 5
    print(p[0].fd)
    print(a.fd)
    print(b.fd)


main()
