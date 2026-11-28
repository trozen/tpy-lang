# A pointer-repr Optional local FIRST bound inside a compound statement from
# the Optional field of a dying temporary: the whole Optional is held in the
# write's own storage (the @nocopy payload proves it moves, never copies).
from tpy import int32, Own, nocopy


@nocopy
class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    o: A | None

    def __init__(self, n: int32) -> None:
        self.o = A(n)


def show(x: A | None) -> int32:
    return -1 if x is None else x.n


class Ctx:
    def __enter__(self) -> int32:
        return 1

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def make_holder(n: int32) -> Own[Holder]:
    return Holder(n)


def in_if(n: int32) -> int32:
    if n > 0:
        # if arm
        p = make_holder(n).o  # tpyc: ok
    else:
        p = None
    if p is not None:
        p.n += 1
    return show(p)


def in_with(n: int32) -> int32:
    with Ctx():
        # with body
        p = make_holder(n).o  # tpyc: ok
    if p is not None:
        p.n += 1
    return show(p)


def in_try_finally(n: int32) -> int32:
    try:
        # try / finally body
        p = make_holder(n).o  # tpyc: ok
    finally:
        print("branch finally")
    if p is not None:
        p.n += 1
    return show(p)


def in_try_except(n: int32) -> int32:
    try:
        # try / except body
        p = make_holder(n).o  # tpyc: ok
    except ValueError:
        p = None
    if p is not None:
        p.n += 1
    return show(p)


def in_for(n: int32) -> int32:
    p: A | None = None
    for i in range(1):
        # for body
        p = make_holder(n + i).o  # tpyc: ok
    if p is not None:
        p.n += 1
    return show(p)


def in_while(n: int32) -> int32:
    k = 0
    p: A | None = None
    while k < 1:
        # while body
        p = make_holder(n).o  # tpyc: ok
        k += 1
    if p is not None:
        p.n += 1
    return show(p)


def main() -> None:
    print("branch if", in_if(4), in_if(0))
    print("branch with", in_with(5))
    tf = in_try_finally(6)
    print("branch try-finally", tf)
    print("branch try-except", in_try_except(7))
    print("branch for", in_for(8))
    print("branch while", in_while(9))
