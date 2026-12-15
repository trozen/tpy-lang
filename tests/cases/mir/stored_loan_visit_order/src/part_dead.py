# Dead branches (contradictory tests on one Optional) decide nothing: an alias
# of a loop temporary taken only there keeps no older record; and a view read
# through a local bound to a parameter's inline record field.
from typing import Optional
from tpy import StrView, int32
from fixtures import Tok, ident, set_v


def sv2(t: Tok, a: Tok, h2: Tok, v: StrView) -> Tok:
    set_v(a, h2.s)
    set_v(t, v)
    return t


# the only alias of the loop temporary lies in a dead branch: no summary slot
# (`h` itself keeps the temporary past its statement)
def dead_alias(a: Tok, x: str, c: bool, opt: Optional[int32]) -> None:  # tpyc: mir(conflict /scope_end/) mir_summary(known)
    buf = x + "!"
    h = a
    h2 = a
    if opt is None:
        while c:
            h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/)
            set_v(a, h2.s)
            set_v(h, buf)
            if opt is not None:
                h2 = h  # never runs
    print("dead_alias", len(a.s))


# the same with the temporary built inside one call; the read in the dead
# branch keeps `h` live, hence the scope_end its twin below does not have
# (BUGS.md#mir-liveness-reads-presence-dead-code)
def dead_alias_call(a: Tok, x: str, c: bool, opt: Optional[int32]) -> None:  # tpyc: mir(conflict /scope_end/)
    buf = x + "!"
    h = a
    h2 = a
    if opt is None:
        while c:
            h = sv2(Tok(x), a, h2, buf)  # tpyc: warning(/Result borrows from temporary/)
            if opt is not None:
                h2 = h  # never runs
    print("dead_alias_call", len(a.s))


# its twin without the dead branch
def no_dead_alias_call(a: Tok, x: str, c: bool, opt: Optional[int32]) -> None:  # tpyc: mir(certified)
    buf = x + "!"
    h = a
    h2 = a
    if opt is None:
        while c:
            h = sv2(Tok(x), a, h2, buf)  # tpyc: warning(/Result borrows from temporary/)
    print("no_dead_alias_call", len(a.s))


class Box:
    t: Tok

    def __init__(self, x: str) -> None:
        self.t = Tok(x)


# `src.s` reads a parameter's inline record field through a local
# (BUGS.md#mir-param-inline-field-view-read-uncovered)
def inline_field(a: Tok, b: Box, x: str, cond: bool, add: bool, c: bool) -> None:  # tpyc: mir(incomplete /view member read of an object with no stored loan/)
    bad = a
    src = b.t
    if add:
        local = Tok(x)
        bad = local
    dst = a
    if cond:
        dst = b.t
    while c:
        bad.s = x
        set_v(dst, src.s)
    print("inline_field", len(a.s))


def main() -> None:
    a = Tok("abc")
    dead_alias(a, "xy", False, None)
    dead_alias_call(a, "xy", False, None)
    no_dead_alias_call(a, "xy", False, None)
    inline_field(a, Box("q"), "xy", True, True, False)
