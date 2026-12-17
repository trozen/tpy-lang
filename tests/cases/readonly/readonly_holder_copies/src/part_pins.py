# An owned readonly receiver runs a method's readonly variant at every
# binder: a parameter, loop variables (function, generator, async,
# comprehension), unpack targets and match captures.
import asyncio
from typing import Iterator

from tpy import Own, dispatch, int32, readonly


class P:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @dispatch
    @readonly
    def m(self) -> int32:
        return 2

    @dispatch
    @readonly(False)
    def m(self) -> int32:
        self.n += 1
        return 1


def opt_param(o: Own[readonly[P]] | None) -> int32:
    if o is not None:
        return o.m()  # tpyc: ok
    return 0


def mk_list() -> Own[readonly[list[P]]]:
    return [P()]


def mk_pair() -> Own[readonly[tuple[P, int32]]]:
    return (P(), 1)


def loop_fresh() -> int32:
    out = 0
    for x in mk_list():
        out += x.m()  # tpyc: ok
    return out


# comprehension: a clause over a fresh readonly list binds its variable
# const, as the for statement does.
def comp_fresh() -> Own[list[int32]]:
    return [x.m() for x in mk_list()]  # tpyc: ok


def unpack_fresh() -> int32:
    r, n = mk_pair()
    return r.m() + n  # tpyc: ok


# generator: the frame's loop variable over a fresh readonly list.
def gen_loop() -> Iterator[int32]:
    for x in mk_list():
        yield x.m()  # tpyc: ok


def mk_opts() -> Own[readonly[list[P | None]]]:
    xs: list[P | None] = [P(), None]
    return xs


# generator: an `enumerate` unpack target over a fresh readonly list of
# Optionals, narrowed.
def gen_enumerate() -> Iterator[int32]:
    for i, p in enumerate(mk_opts()):
        yield p.m() + i if p is not None else -1  # tpyc: ok


async def step() -> int32:
    return 0


# async: the frame's loop variable across a suspension.
async def async_loop() -> int32:
    s = 0
    for x in mk_list():
        k = await step()
        s += x.m() + k  # tpyc: ok
    return s


class Bx:
    p: P

    def __init__(self, p: Own[P]) -> None:
        self.p = p


def mk_p() -> Own[readonly[P]]:
    return P()


def mk_box() -> Own[readonly[Bx]]:
    return Bx(P())


# match: a capture of a fresh, an owned and a keyword-bound readonly value.
def match_fresh() -> int32:
    match mk_p():
        case x:
            return x.m()  # tpyc: ok


def match_owned() -> int32:
    p = mk_p()
    match p:
        case x:
            return x.m()  # tpyc: ok


def match_keyword() -> int32:
    match mk_box():
        case Bx(p=inner):
            return inner.m()  # tpyc: ok
    return 0


def main() -> None:
    print("pin opt param", opt_param(P()), opt_param(None))
    print("pin loop", loop_fresh())
    print("pin comprehension", comp_fresh())
    print("pin unpack", unpack_fresh())
    print("pin gen", list(gen_loop()))
    print("pin gen enumerate", list(gen_enumerate()))
    print("pin async", asyncio.run(async_loop()))
    print("pin match", match_fresh(), match_owned(), match_keyword())
