# A match capture over a union of records, bound in an `if` arm and read
# after the `if`: the capture would be declared ahead of the statement that
# holds the match, which is not supported yet
# (BUGS.md#match-capture-hoist-owned-or-guarded).
from tpy import int32


class P:
    def __init__(self, v: int32) -> None:
        self.v = v


class Q:
    def __init__(self, w: int32) -> None:
        self.w = w


def f(u: P | Q, c: bool) -> None:
    if c:
        match u:  # tpyc: error(/stmt\.match/)
            case P() as x:
                pass
            case Q():
                return
    else:
        return
    x.v = 77
    print(u.v if isinstance(u, P) else 0)


f(P(1), True)
