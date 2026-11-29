# Conversions inside closures, comprehensions, generators, try/finally,
# with and @error_return bodies.
from typing import Iterator
from tpy import int32, error_return, ReturnException
from fixtures import Node, Holder, show, bump, peek


def clos(h: Holder, w: Node) -> int32:
    u = h.u
    bump(u)  # written through: `u` is a mutable borrow

    def f() -> int32:
        return peek(u, w)  # captured borrow passed read-only

    return f()


def gen(k: int32) -> Iterator[int32]:
    u: Node | int32 = Node(k)
    yield 1
    # No second alias reaches the frame's own storage: passing it to a
    # mutable parameter does not build
    # (BUGS.md#resumable-union-local-copies-reference).
    yield show(u)  # frame-slot read passed read-only


class Guard:
    def __enter__(self) -> int32:
        return 0

    def __exit__(self, et, ev, tb) -> None:
        pass


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def er(h: Holder, w: Node) -> int32:
    a = h.u
    bump(a)  # written through: `a` is a mutable borrow
    return peek(a, w)  # in an @error_return body


def main() -> None:
    n = Node(1)
    h = Holder(n)
    hn = h.u
    if isinstance(hn, Node):
        print("closure", clos(h, hn))
        xs: list[Node | int32] = [Node(5), 7]
        x0 = xs[0]
        if isinstance(x0, Node):
            vs = [peek(u, x0) for u in xs]  # loop variable passed read-only
            print("comp", vs[0], vs[1])
        for y in gen(3):
            print("frame_read", y)
        a = h.u
        try:
            bump(a)
        finally:
            print("finally", peek(a, hn))  # passed read-only in a finally body
        with Guard():
            print("with", peek(a, hn))  # in a with body
        try:
            print("error_return", er(h, hn))
        except Bad:
            print("error_return raised")
