# MIR facts follow only the CFG edges presence proves feasible: a store in a
# dead branch (`if opt is None: if opt is not None:`) is no escape.
from typing import Optional
from tpy import StrView, int32

from fixtures import Tok, set_v
import part_flow
import part_findings
import part_generators
import part_kills
import part_readers
import part_summaries


# free function: the dead store is no escape; the summary stays known
def g(a: Tok, x: str, flag: bool) -> int32:  # tpyc: mir(covered) mir_summary(known)
    buf = x + "!"
    opt: Optional[int32] = None
    if flag:
        opt = 1
    if opt is None:
        if opt is not None:
            set_v(a, buf)  # the subject: never runs
    return 1


def caller(x: str, flag: bool) -> int32:  # tpyc: mir(covered)
    a = Tok(x)
    n = g(a, x, flag)
    return n + len(a.s)


# method: a dead store through self
class Keeper:
    s: StrView

    def __init__(self, x: str) -> None:
        self.s = x

    def keep(self, x: str, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
        buf = x + "!"
        if opt is None:
            if opt is not None:
                self.s = buf  # the subject: never runs
        return len(self.s)


# constructor: fields first, then a dead store into the built record
class Built:
    s: StrView

    def __init__(self, x: str, opt: Optional[int32]) -> None:  # tpyc: mir(covered) mir_summary(known)
        self.s = x
        buf = x + "!"
        if opt is None:
            if opt is not None:
                self.s = buf  # the subject: never runs


# line facts: the dead rebind of `v` never reaches the read after the join
def line_facts(x: str, opt: Optional[int32]) -> int32:  # tpyc: mir(covered)
    buf = x + "!"
    v: StrView = x
    if opt is None:
        if opt is not None:
            v = buf
    n = len(v)  # tpyc: mir_borrows(v, x)
    return n + len(buf)


def main() -> None:
    print("free:", caller("a", True), caller("b", False))
    k = Keeper("k")
    print("method:", k.keep("y", None), k.s)
    b = Built("c", None)
    print("ctor:", b.s)
    print("line:", line_facts("ab", None))
    part_summaries.main()
    part_findings.main()
    part_kills.main()
    part_flow.main()
    part_generators.main()
    part_readers.main()


main()
