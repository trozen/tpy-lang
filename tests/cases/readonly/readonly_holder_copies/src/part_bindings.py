# The holder fact is each binding's own, from the type it binds: a walrus, an
# unpack target, a loop variable, a `with` target, a match capture.
from typing import Callable

from tpy import Own, int32, readonly

from fixtures import A, mk, show, take


def walrus_del() -> None:
    if (w := mk(1)).v > 0:
        show("walrus", w)
        del w  # tpyc: ok


def loop_del(xs: readonly[list[A]]) -> None:
    for x in xs:
        del x  # tpyc: ok
    show("loop del", xs[0])


# a readonly list holder: an owning sink copies it, and iterating it at
# its last use lends its elements.
def take_list(ys: Own[list[A]]) -> int32:  # tpyc: warning(/never consumed/)
    return len(ys)


def list_holder() -> None:
    xs: readonly[list[A]] = [A(2), A(3)]
    print("list holder take", take_list(xs))  # tpyc: warning(/copies list\[A\] into owned storage/)
    for x in xs:
        show("list holder", x)


# a binding of `x` holding a readonly object in one arm, a mutable one in
# the other: the second moves.
def branch(c: bool) -> int32:
    if c:
        x = mk(4)
        return take(x)  # tpyc: warning(/copies A into owned storage/)
    else:
        x = A(5)
        return take(x)  # tpyc: ok


class Cm:
    a: A

    def __init__(self) -> None:
        self.a = A(6)

    def __enter__(self) -> readonly[A]:
        return self.a

    def __exit__(self, t: None, e: None, b: None) -> None:
        pass


def with_target() -> None:
    with Cm() as e:
        print("with take", take(e))  # tpyc: warning(/copies A into owned storage/)


def match_arm(o: readonly[A] | None) -> int32:
    match o:
        case A() as m:
            return take(m)  # tpyc: warning(/copies A into owned storage/)
        case _:
            return -1


def mkt_a(v: int32) -> Own[readonly[tuple[A, int32]]]:
    return (A(v), v)


# an escaping closure over a readonly tuple local holds its own copy.
def tuple_closure() -> Callable[[], int32]:
    t = mkt_a(9)

    def g() -> int32:  # tpyc: warning(/Escaping closure 'g' copies 't' when it is created/)
        return t[0].v + t[1]
    return g


def main() -> None:
    walrus_del()
    loop_del([A(7)])
    list_holder()
    print("branch", branch(True), branch(False))
    with_target()
    print("match", match_arm(A(8)), match_arm(None))
    print("tuple closure", tuple_closure()())
