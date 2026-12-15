# Summaries: a parameter write, a writing call and a global access in a dead
# branch publish nothing; the summary stays known and its caller covered.
from typing import Optional
from tpy import int32

from fixtures import Box, bump

G = 42


# a dead field write of a parameter
def field_write(b: Box, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    if opt is None:
        if opt is not None:
            b.n = 1  # the subject: never runs
    return b.n


# a dead call that writes a parameter
def call_write(b: Box, opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    if opt is None:
        if opt is not None:
            bump(b)  # the subject: never runs
    return b.n


def read_g() -> int32:
    return G


# a dead global write: no global access in the summary
def global_write(opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    global G
    if opt is None:
        if opt is not None:
            G = 3  # the subject: never runs
    return 1


# a dead call reading a global: its read is no read of this body
def global_read(opt: Optional[int32]) -> int32:  # tpyc: mir(covered) mir_summary(known)
    res = 1
    if opt is None:
        if opt is not None:
            res = read_g()  # the subject: never runs
    return res


def callers(b: Box) -> int32:  # tpyc: mir(covered)
    return field_write(b, None) + call_write(b, None) + global_write(None) + global_read(None)


def main() -> None:
    b = Box(5)
    print("summaries:", callers(b), b.n, G)
