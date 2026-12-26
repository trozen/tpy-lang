# A @nocopy local handed to an `Own` parameter at its last use is moved only
# where every binding owns its object; here a later one borrows.
from tpy import Own, int32, nocopy


@nocopy
class Handle:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def take(h: Own[Handle]) -> None:
    print(h.n)


def relay(other: Handle) -> None:
    h = Handle(1)
    for i in range(2):
        if i == 1:
            take(h)  # tpyc: error(/@nocopy type 'Handle' cannot be passed as argument 'h' Own\[Handle\]. Only the original owner can be moved at its last use/)
            break
        h = other


relay(Handle(2))
