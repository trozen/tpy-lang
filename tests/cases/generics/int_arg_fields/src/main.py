# Integer type arguments reach a generic's fields: Send/Sync at a bound
# and at an open extent, default construction, members and captures.
from tpy import Array, Send, int32, assert_send, assert_sync
import part_default
import part_members


class S:
    def __init__(self, n: int32) -> None:
        self.n = n


class Inline[T, N: int]:
    items: Array[T, N]


# A `(Send)` marker at an open extent: Array[int32, N] holds int32, Send.
class Ring[N: int](Send):  # tpyc: ok
    items: Array[int32, N]


# An open extent in a generic body: Inline[S, N] holds S, which is Send.
class Holder[N: int]:
    def check(self) -> None:
        assert_send[Inline[S, N]]()  # tpyc: ok
        print("open extent: send ok")


def main() -> None:
    # Inline[S, 2] holds Array[S, 2], Send and Sync since S is.
    assert_send[Inline[S, 2]]()  # tpyc: ok
    assert_sync[Inline[S, 2]]()  # tpyc: ok
    print("send: ok")
    Holder[2]().check()
    part_default.main()
    part_members.main()


main()
