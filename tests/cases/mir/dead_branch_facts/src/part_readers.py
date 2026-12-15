# Readers of dead code: an inline sum write, a scoped owned local and an
# owned record handed on, each only in a dead branch, refuse and publish nothing.
from typing import Optional
from tpy import Own, int32

from fixtures import Item


class Shelf:
    it: Item

    def __init__(self) -> None:
        self.it = Item(0)


def sink(it: Own[Item]) -> int32:
    s = Shelf()
    s.it = it
    return s.it.n


# an inline scalar sum emptied only in a dead branch (payload ends: the
# write would end the engaged payload)
def scalar_sum(opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    o: Optional[int32] = 1
    if opt is None:
        if opt is not None:
            o = None  # the subject: never runs
    return 0 if o is None else o


# a scoped owned local begun only in a dead branch that falls through: its
# scope ends on an edge into the live code, which the scope-end and
# scope-conflict walks must not take (the initialization filter itself is
# pinned by test_reuse.py `dead_copied`)
def scoped(x: str, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    n = 0
    if opt is None:
        if opt is not None:
            s = x + "?"  # the subject: never runs
            n = len(s)
    return n


# an owned record handed on only in a dead branch (private storage)
def handed(opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    item = Item(1)
    if opt is None:
        if opt is not None:
            return sink(item)  # the subject: never runs
    return item.n


# the same with a second name for it, which the live path reads (sema copies
# a record a name still reads after its hand-off, so no borrow of it is live
# at the transfer)
def handed_borrowed(opt: Optional[int32]) -> int32:  # tpyc: mir(certified) mir_summary(known)
    item = Item(1)
    v = item
    if opt is None:
        if opt is not None:
            return sink(item)  # the subject: never runs
    return v.n


def main() -> None:
    print("readers:", scalar_sum(None), scoped("r", None), handed(None), handed_borrowed(None))
