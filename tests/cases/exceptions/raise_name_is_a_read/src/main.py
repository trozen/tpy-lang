# `raise e` reads `e`: an owning use of `e` before it copies with a warning or
# shares, and the raised exception keeps its data. One section per position.
import asyncio
from typing import Iterator
from tpy import Own, int32
from fixtures import E1, Store
import part_raise_forms


class Guard:
    def __enter__(self) -> int32:
        return 1

    def __exit__(self, et, ev, tb) -> None:
        print("guard exit")


def argument(s: Store) -> None:
    e = E1([1, 2])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    raise e


def owned_parameter(e: Own[E1], s: Store) -> None:
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    raise e


def binding() -> None:
    e = E1([1, 2])
    # Shares: the append is seen through the raised exception.
    f = e  # tpyc: ok
    f.n.append(3)
    raise e


def list_element() -> None:
    e = E1([1, 2])
    ys = [e]  # tpyc: warning(/copies E1 into owned storage/)
    print("list", len(ys))
    raise e


def tuple_element() -> None:
    e = E1([1, 2])
    t = (e, 1)  # tpyc: ok
    t[0].n.append(3)
    raise e


def closure(s: Store) -> None:
    e = E1([1, 2])

    # The closure's only read of `e` is its raise.
    def fail() -> None:
        raise e

    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    fail()


def branch(s: Store, last: bool) -> None:
    e = E1([1, 2])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    if last:
        raise e
    print("not raised")


def loop(s: Store) -> None:
    e = E1([1, 2])
    for i in range(2):
        s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
        if i == 1:
            raise e


def in_finally(s: Store) -> None:
    e = E1([1, 2])
    try:
        s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    finally:
        raise e


def in_with(s: Store) -> None:
    e = E1([1, 2])
    with Guard():
        s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
        raise e


def match_arm(s: Store, k: int32) -> None:
    e = E1([1, 2])
    match k:
        case 1:
            s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
            raise e
        case _:
            print("other")


def generator(s: Store) -> Iterator[int32]:
    e = E1([1, 2])
    yield 1
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    yield 2
    if len(s.n) == 2:
        raise e


async def coroutine(s: Store) -> int32:
    e = E1([1, 2])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    await asyncio.sleep(0)
    if len(s.n) == 2:
        raise e
    return 0


def not_raised_again(s: Store) -> None:
    e = E1([1, 2])
    # No read of `e` follows: still a move.
    s.keep(e)  # tpyc: ok
    raise E1([1])


def main() -> None:
    s = Store()
    try:
        argument(s)
    except E1 as x:
        print("argument", len(x.n), len(s.n))
    try:
        s.fail()
    except E1 as x:
        print("method", len(x.n))
    try:
        owned_parameter(E1([1, 2]), s)
    except E1 as x:
        print("owned parameter", len(x.n))
    try:
        binding()
    except E1 as x:
        print("binding", len(x.n))
    try:
        list_element()
    except E1 as x:
        print("list element", len(x.n))
    try:
        tuple_element()
    except E1 as x:
        print("tuple element", len(x.n))
    try:
        closure(s)
    except E1 as x:
        print("closure", len(x.n))
    try:
        branch(s, False)
        branch(s, True)
    except E1 as x:
        print("branch", len(x.n))
    try:
        loop(s)
    except E1 as x:
        print("loop", len(x.n))
    try:
        in_finally(s)
    except E1 as x:
        print("finally", len(x.n))
    try:
        in_with(s)
    except E1 as x:
        print("with", len(x.n))
    try:
        match_arm(s, 2)
        match_arm(s, 1)
    except E1 as x:
        print("match arm", len(x.n))
    try:
        for i in generator(s):
            print("yield", i)
    except E1 as x:
        print("generator", len(x.n))
    try:
        asyncio.run(coroutine(s))
    except E1 as x:
        print("async", len(x.n))
    try:
        not_raised_again(s)
    except E1 as x:
        print("not raised again", len(x.n), len(s.n))
    part_raise_forms.main()


main()
