# Own parameter sources: an alias of an Own parameter the body never rebinds
# stays admitted (a rebound one is refused until
# BUGS.md#own-param-rebind-clobbers-alias is fixed), and so do a rebind of
# an Own parameter nothing aliases and an Optional declared from a rebound one.
import asyncio
from typing import Iterator

from tpy import Own, int32

from fixtures import P


def take(p: Own[P]) -> Own[P]:
    return p


# alias of a non-rebound Own parameter: a write through the alias shows on it
def own_alias_gen(p: Own[P]) -> Iterator[int32]:
    x = p  # tpyc: ok
    yield 0
    x.n += 100
    yield p.n
    kept = take(p)
    yield kept.n


async def own_alias_co(p: Own[P]) -> int32:
    x = p  # tpyc: ok
    await asyncio.sleep(0)
    x.n += 100
    kept = take(p)
    return kept.n


# rebind of an Own parameter nothing aliases
def own_rebind_gen(p: Own[P]) -> Iterator[int32]:
    yield p.n
    p = P(9)  # tpyc: ok
    p.n += 1
    kept = take(p)
    yield kept.n


# Optional declaration of an Own parameter rebound only before it: the write
# through the Optional shows on the parameter
def own_opt_after_rebind_gen(p: Own[P]) -> Iterator[int32]:
    p = P(9)
    yield 0
    x: P | None = p  # tpyc: ok
    if x is not None:
        x.n += 1
    kept = take(p)
    yield kept.n


# alias of a non-rebound Own parameter through a ternary whose other arm is
# an element: a write through the alias shows on the parameter
def own_mixed_alias_gen(p: Own[P], ps: list[P], a: bool) -> Iterator[int32]:
    x = p if a else ps[0]  # tpyc: ok
    yield 0
    x.n += 100
    yield p.n


def main() -> None:
    for n in own_alias_gen(P(3)):
        print("own alias gen:", n)
    print("own alias co:", asyncio.run(own_alias_co(P(4))))
    for n in own_rebind_gen(P(5)):
        print("own rebind gen:", n)
    for n in own_opt_after_rebind_gen(P(6)):
        print("own opt after rebind gen:", n)
    for n in own_mixed_alias_gen(P(7), [P(8)], True):
        print("own mixed alias gen:", n)
