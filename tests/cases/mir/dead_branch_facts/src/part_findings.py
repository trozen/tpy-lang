# Findings: a live hazard a dead branch used to mask is reported (a dead
# reset, a dead refusal, a dead rebind's "may"); an `Own`
# parameter handed on only in dead code is not; a dead read still keeps a
# holder live (liveness reads no presence fact).
from typing import Optional
from tpy import Own, StrView, int32

from fixtures import Item, Tok
from part_flow import Holder, copy_s


# masked live hazard: the dead reset no longer hides the store of `buf`
def masked(a: Tok, x: str, opt: Optional[int32]) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    a.s = buf  # tpyc: warning(/'buf' is freed when 'masked' returns, but 'a.s' keeps a view of it/)
    if opt is None:
        if opt is not None:
            a.s = x


# only reads `t`: sema warns it is never consumed
def consume(t: Own[Tok]) -> int32:  # tpyc: warning(/Own\[Tok\] param 't' is never consumed/)
    return len(t.s)


# `Own` parameter handed on only in dead code: the store stays evidence;
# sema warns as it does for any `Own` parameter handed on on some paths only
def own_dead(p: Own[Tok], x: str, flag: bool, opt: Optional[int32]) -> int32:  # tpyc: mir(conflict /store_escape/) warning(/Own\[Tok\] param 'p' is never consumed/)
    buf = x + "!"
    p.s = buf
    if opt is None:
        if opt is not None:
            p.s = x
            if flag:
                return consume(p)  # the subject: never runs
    return 1


# liveness residue (BUGS.md#mir-liveness-reads-presence-dead-code): the dead
# read keeps `r` live across the append
def rebind_dead_read(other: Item, opt: Optional[int32]) -> int32:  # tpyc: mir(conflict /replacement/)
    xs = [Item(1)]
    r = xs[0]
    if opt is None:
        if opt is not None:
            r = other
    # sema warns while `r` is bound, read after or not
    xs.append(Item(2))  # tpyc: warning(/Mutation of 'xs' while borrowed/)
    if opt is None:
        if opt is not None:
            return r.n  # the subject: a dead read
    return 0


# a refusal in dead code no longer hides a live store: the unseeded loan
# is read only in the dead branch
def refusal_hid(a: Tok, b: Holder, x: str, opt: Optional[int32]) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    a.s = buf  # tpyc: warning(/'buf' is freed when 'refusal_hid' returns, but 'a.s' keeps a view of it/)
    src = b.t
    if opt is None:
        if opt is not None:
            copy_s(a, src.s)  # the subject: never runs


# a dead rebind made the replacement a "may" (either object); now only
# `xs[0]` reaches `r`, so the warning is certain. Never called: the read
# after the append is the hazard itself.
def rebind_dead(other: Item, opt: Optional[int32]) -> int32:  # tpyc: mir(conflict /replacement/)
    xs = [Item(1)]
    r = xs[0]
    if opt is None:
        if opt is not None:
            r = other  # the subject: never runs
    xs.append(Item(2))  # tpyc: warning(/Mutation of 'xs' while borrowed/) warning(/but 'r' still refers to them/)
    return r.n


def main() -> None:
    a = Tok("a")
    masked(a, "m", None)
    refusal_hid(Tok("r"), Holder("h"), "q", None)
    print("findings:", own_dead(Tok("o"), "p", True, None), rebind_dead_read(Item(3), None))
