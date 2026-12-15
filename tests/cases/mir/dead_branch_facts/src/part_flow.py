# Control-flow shapes: narrowing by an early return, a stored bool, a dead
# `continue` or `break` in a loop, and a branch dead by a field test.
from typing import Optional
from tpy import StrView, int32

from fixtures import Tok, ident, set_v


# narrowing by an early return: the second test never holds
def early_return(a: Tok, x: str, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    buf = x + "!"
    if opt is None:
        return 0
    if opt is None:
        set_v(a, buf)  # the subject: never runs
    return 1


# a stored bool correlated with the narrowing
def stored_bool(a: Tok, x: str, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    buf = x + "!"
    none = opt is None
    if none:
        if opt is not None:
            set_v(a, buf)  # the subject: never runs
    return 1


# a dead store and `continue` in a for loop
def for_continue(a: Tok, x: str, n: int32, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    total = 0
    for i in range(n):
        buf = x + "!"
        if opt is None:
            if opt is not None:
                set_v(a, buf)  # the subject: never runs
                continue
        total += i
    return total


# a dead store and `break` in a for loop
def for_break(a: Tok, x: str, n: int32, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    total = 0
    for i in range(n):
        buf = x + "!"
        if opt is None:
            if opt is not None:
                set_v(a, buf)  # the subject: never runs
                break
        total += i
    return total


# a dead store, rebind and `continue` in a while loop; the dead borrow still
# refuses the storage certificate (BUGS.md#mir-storage-borrow-demand-at-dead-point)
def while_continue(c: bool, flag: bool, a: Tok, safe: Tok, x: str) -> int:  # tpyc: mir(covered)
    buf = x + "!"
    opt: Optional[int32] = None
    if flag:
        opt = 1
    h = safe
    total = 0
    while c:
        # sema warns as if the dead `h = ident(alias_tok)` ran
        # (BUGS.md#sema-rebind-warning-from-dead-branch)
        tok = Tok(x)  # tpyc: warning(/'h' will not keep the object it was given/)
        alias_tok = tok
        set_v(a, tok.s)
        total += len(h.s)
        h = safe
        if opt is None:
            if opt is not None:
                set_v(alias_tok, buf)  # the subject: never runs
                h = ident(alias_tok)
                continue
        c = False
    return total


class Holder:
    opt: Optional[int32]
    t: Tok

    def __init__(self, x: str) -> None:
        self.opt = None
        self.t = Tok(x)


def copy_s(dst: Tok, src: StrView) -> None:
    dst.s = src


# dead only by a field test: the first preparation phase does not prove it
# (BUGS.md#mir-phase1-presence-field-test-dead-refusal)
def field_test(a: Tok, b: Holder) -> int32:  # tpyc: mir(incomplete /view member read of an object with no stored loan/)
    src = b.t
    if b.opt is None:
        if b.opt is not None:
            copy_s(a, src.s)  # the subject: never runs
    return 1


# an unseeded loan in the live arm whose join block comes first in body
# order (it is numbered through the dead arm): the body refuses with the
# dependency gap, and the bodies beside it keep their warnings
def unseeded_join(a: Tok, b: Holder, opt: Optional[int32]) -> int32:  # tpyc: mir(incomplete /dependencies: view member read/)
    src = b.t
    n = 0
    if opt is None:
        if opt is not None:
            n = 1  # never runs
        else:
            copy_s(a, src.s)
        n += 3
    return n


# the warning beside it, which a crash in the refused body would drop
def escape_beside(a: Tok, x: str) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    a.s = buf  # tpyc: warning(/'buf' is freed when 'escape_beside' returns/)


def main() -> None:
    a = Tok("a")
    print("flow:", early_return(a, "e", None), early_return(a, "e", 1), stored_bool(a, "s", None),
          for_continue(a, "f", 4, None), for_break(a, "b", 4, None))
    print("flow:", while_continue(True, False, a, Tok("w"), "x"), field_test(a, Holder("h")), a.s)
    u = Tok("u")
    escape_beside(Tok("e"), "z")
    print("flow: unseeded", unseeded_join(u, Holder("j"), None), u.s)
