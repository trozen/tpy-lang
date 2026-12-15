# Reachable-path kills: a selection a reachable write ends keeps its branch
# feasible, so the store there stays an escape.
from typing import Optional
from tpy import int32

from fixtures import Tok, mark, set_v


# reassigned from another Optional
def from_copy(a: Tok, x: str, other: Optional[int32]) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    opt: Optional[int32] = None
    opt = other
    if opt is not None:
        set_v(a, buf)  # the subject: reachable
    return 1


# rebound in a loop round the back edge
def in_loop(a: Tok, x: str, n: int32) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    opt: Optional[int32] = None
    i = 0
    while i < n:
        if opt is not None:
            set_v(a, buf)  # the subject: reachable on the second pass
        opt = i
        i += 1
    return 1


# a field selection a callee write ends
def callee_write(a: Tok, x: str) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    if a.m is None:
        mark(a)
        if a.m is not None:
            set_v(a, buf)  # the subject: reachable
    return 1


# a field selection a write through an alias ends
def alias_write(a: Tok, x: str) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    b = a
    if a.m is None:
        b.m = 2
        if a.m is not None:
            set_v(a, buf)  # the subject: reachable
    return 1


# a second parameter that may alias the first
def two(a: Tok, b: Tok, x: str) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    if a.m is None:
        b.m = 1
        if a.m is not None:
            set_v(a, buf)  # the subject: reachable when a is b
            return 1
    return 0


# a stored bool carrying a field selection, then an aliasing write
def stored_bool(a: Tok, b: Tok, x: str) -> int32:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    flag = a.m is None
    b.m = 1
    if flag:
        if a.m is not None:
            set_v(a, buf)  # the subject: reachable when a is b
            return 1
    return 0


def main() -> None:
    # Each call gets its own record; none is read after a store of a dead local.
    print("kills:", from_copy(Tok("a"), "a", 1), in_loop(Tok("b"), "b", 3), callee_write(Tok("c"), "c"),
          alias_write(Tok("d"), "d"))
    t = Tok("e")
    u = Tok("f")
    print("kills:", two(t, t, "e"), stored_bool(u, u, "f"))
