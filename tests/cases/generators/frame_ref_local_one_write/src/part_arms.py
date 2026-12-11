# Frame bindings inside a suspending `finally` and `match` arm, first and
# rebinding, and the plain-function twin of the frame rebind.
import asyncio
from typing import Iterator

from tpy import int32

from fixtures import H, P


# try/finally: the local is bound in the finally, after the try body yielded
def finally_gen(h: H, d: P) -> Iterator[int32]:
    v = h.a
    try:
        yield v.n
    finally:
        v = d  # tpyc: ok
        # The suspension inside the finally is the subject; the warning is
        # the price of writing one (an abandoned generator skips the rest).
        yield v.n  # tpyc: warning(/'yield' inside 'finally'/)
        v.n += 100
    yield d.n


# the FIRST binding of the local is inside the finally, after the try body
# yielded: the frame slot is declared there and aliases its source
def finally_first_gen(d: P) -> Iterator[int32]:
    try:
        yield 0
    finally:
        w = d  # tpyc: ok
        yield w.n  # tpyc: warning(/'yield' inside 'finally'/)
        w.n += 100
    yield d.n


async def finally_first_co(d: P) -> int32:
    try:
        await asyncio.sleep(0)
    finally:
        w = d  # tpyc: ok
        await asyncio.sleep(0)
        w.n += 100
    return d.n


async def finally_co(h: H, d: P) -> int32:
    v = h.a
    try:
        await asyncio.sleep(0)
    finally:
        v = d  # tpyc: ok
        await asyncio.sleep(0)
        v.n += 100
    return d.n


# match arm: the local is bound in the arm, which then suspends
def match_gen(h: H, k: int32) -> Iterator[int32]:
    v = h.a
    match k:
        case 1:
            v = h.xs[0]  # tpyc: ok
            yield v.n
            v.n += 40
        case _:
            v = h.pp  # tpyc: ok
            yield v.n
            v.n += 50
    yield h.xs[0].n + h.a.n


# the FIRST binding is in the suspending arm: no binding before the match
def match_first_gen(h: H, k: int32) -> Iterator[int32]:
    match k:
        case 1:
            w = h.xs[0]  # tpyc: ok
            yield w.n
            w.n += 40
        case _:
            w = h.pp  # tpyc: ok
            yield w.n
            w.n += 50
    yield h.xs[0].n + h.a.n


async def match_first_co(h: H, k: int32) -> int32:
    match k:
        case 1:
            w = h.xs[1]  # tpyc: ok
            await asyncio.sleep(0)
            w.n += 40
        case _:
            w = h.a  # tpyc: ok
            await asyncio.sleep(0)
            w.n += 50
    return h.xs[1].n + h.a.n


async def match_co(h: H, k: int32) -> int32:
    v = h.a
    match k:
        case 1:
            v = h.xs[1]  # tpyc: ok
            await asyncio.sleep(0)
            v.n += 40
        case _:
            await asyncio.sleep(0)
    return h.xs[1].n + h.a.n


# plain-function twin: the same rebind aliases each source in turn
def sync_twin(d: P, h: H) -> int32:
    v = h.pp
    v.n += 1
    v = d  # tpyc: ok
    v.n += 1
    v = h.geth().a  # tpyc: ok
    v.n += 1
    return h.a.n + d.n


def main() -> None:
    h = H()
    d = P(3)
    for n in finally_gen(h, d):
        print("finally gen:", n)
    h2 = H()
    d2 = P(3)
    print("finally co:", asyncio.run(finally_co(h2, d2)))
    h3 = H()
    for n in match_gen(h3, 1):
        print("match gen:", n)
    h4 = H()
    for n in match_gen(h4, 2):
        print("match gen default:", n)
    h5 = H()
    print("match co:", asyncio.run(match_co(h5, 1)))
    print("sync twin:", sync_twin(P(9), H()))
    d3 = P(4)
    for n in finally_first_gen(d3):
        print("finally first gen:", n)
    d4 = P(4)
    print("finally first co:", asyncio.run(finally_first_co(d4)), d4.n)
    h6 = H()
    for n in match_first_gen(h6, 1):
        print("match first gen:", n)
    h7 = H()
    for n in match_first_gen(h7, 2):
        print("match first gen default:", n)
    h8 = H()
    print("match first co:", asyncio.run(match_first_co(h8, 2)))
