# A holder of a readonly object never gives it away: every owning sink copies
# it (warned); the sections here show the copies in their output.
import asyncio
from typing import Iterable

from tpy import Own, copy, int32, readonly

from fixtures import A, C, keep, mk, mkc, show, take, takec
import part_optional
import part_param
import part_frames
import part_tuple


# declared value local: every owning sink copies, the local keeps its object.
def local_sinks() -> None:
    p: readonly[A] = A(1)
    print("local take", take(p))  # tpyc: warning(/copies A into owned storage/)
    show("local after take", p)
    xs: list[A] = []
    xs.append(p)  # tpyc: warning(/copies A into owned storage/)
    xs[0].v += 10
    show("local after append", p)
    print("local copy", take(copy(p)))  # tpyc: ok
    keep(p)  # tpyc: warning(/copies A into owned storage/)
    show("local last", p)


# unannotated local of an `Own[readonly[A]]` result: its source's access.
def unannotated() -> None:
    q = mk(6)
    print("unannotated take", take(q))  # tpyc: warning(/copies A into owned storage/)
    show("unannotated after", q)


# a named readonly result is a real copy: the user `__copy__` runs, for a
# name and for the one a conditional expression selects, and at a return of
# an awaited result bound to a name.
def hook(c: bool) -> None:
    c1 = mkc(1)
    n = takec(c1)  # tpyc: warning(/copies C into owned storage/)
    print("hook named", n)
    c2 = mkc(2)
    c3 = mkc(3)
    n = takec(c2 if c else c3)  # tpyc: warning(/copies C into owned storage/)
    print("hook select", n)


async def amkc(v: int32) -> Own[readonly[C]]:
    return C(v)


async def hook_await() -> Own[C]:
    x = await amkc(4)
    return x  # tpyc: warning(/copies C into owned storage/)


def bump_all(ys: Iterable[Own[A]]) -> None:
    for y in ys:
        y.v += 4


# a named container of readonly elements read again copies them, as any
# container does; at its last use it would hand them over through the generic
# `Own[T]` of its iteration (TODO.md "Keep readonly through generic substitution").
def elements() -> None:
    xs = [mk(30)]
    bump_all(xs)  # tpyc: warning(/copies A elements/)
    show("elements after", xs[0])


def main() -> None:
    local_sinks()
    elements()
    unannotated()
    hook(True)
    r = asyncio.run(hook_await())
    print("hook await", r.v)
    part_optional.main()
    part_param.main()
    part_frames.main()
    part_tuple.main()


main()
