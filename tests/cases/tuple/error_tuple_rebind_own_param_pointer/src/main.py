# An `Own[tuple[...]]` parameter rebound while a pointer into an element is
# held is refused (BUGS.md#own-param-rebind-clobbers-alias, scalar twin).
from tpy import Own, Ptr, int32, take_ptr


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


def pair(n: int32) -> Own[tuple[Box, Box]]:
    return (Box(n), Box(n + 1))


def own_param(p: Own[tuple[Box, Box]], out: list[Ptr[Box]]) -> None:
    out.append(take_ptr(p[0]))
    p = pair(9)  # tpyc: error(/a pointer taken from an element of 'p', or an iterator over it, still refers to the object that element was bound to, so the object the rebind of 'p' creates needs storage of its own/)
    print(p[0].n, out[0].n)


own_param(pair(1), [])
