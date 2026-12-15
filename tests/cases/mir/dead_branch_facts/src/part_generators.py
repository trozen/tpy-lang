# Generators: the caller runs at every `yield` and may write any field it
# reaches, so a field selection never outlives a suspension.
from typing import Iterator
from tpy import int32

from fixtures import Tok


# a field test before the `yield` proves nothing after it: the caller sets
# `t.m` between the yields, so the store runs and escapes
def across(t: Tok, x: str) -> Iterator[int32]:  # tpyc: mir(conflict /store_escape/)
    if t.m is None:
        yield 1
        if t.m is not None:
            t.s = x  # tpyc: warning(/'x' is freed when 'across' returns, but 't.s' keeps a view of it/)
            yield 2
    yield 3


# a field test within one resumption still proves the branch dead
def within(t: Tok, x: str) -> Iterator[int32]:  # tpyc: mir(covered)
    yield 1
    if t.m is None:
        if t.m is not None:
            t.s = x  # the subject: never runs
    yield 3


# the same with the field test saved in a boolean before the `yield`: only
# that stored condition holds the field fact, and it ends there too
def saved(t: Tok, x: str) -> Iterator[int32]:  # tpyc: mir(conflict /store_escape/)
    absent = t.m is None
    yield 1
    if absent:
        if t.m is not None:
            t.s = x  # tpyc: warning(/'x' is freed when 'saved' returns, but 't.s' keeps a view of it/)
            yield 2
    yield 3


def main() -> None:
    t = Tok("t")
    for v in across(t, "g" * 3):
        # the write `across` cannot see from its own body; `t.s` is not read
        # after, since it views the generator's own copy of `x`; sema's
        # warning is BUGS.md#generator-argument-field-write-warns-iteration
        t.m = 1  # tpyc: warning(/Mutation of 't' while iterating over it/)
        print("generators:", v, t.m)
    w = Tok("w")
    for v in saved(w, "s" * 3):
        # the write `saved` cannot see from its own body; sema's warning is
        # BUGS.md#generator-argument-field-write-warns-iteration
        w.m = 1  # tpyc: warning(/Mutation of 'w' while iterating over it/)
        print("generators: saved", v, w.m)
    u = Tok("u")
    for v in within(u, "h" * 3):
        print("generators:", v, u.s)
