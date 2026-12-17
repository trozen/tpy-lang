# First bindings inside if / try / while / with / for, and block-local slots.
from tpy import int32

from fixtures import Shape, Sq, Ctx


# first binding inside if / try / while / with / for, lvalue and rvalue
def at_if(q: Sq, n: int32) -> None:
    if n > 0:
        s: Shape = q  # tpyc: ok
    else:
        s = Sq(n)  # tpyc: ok
    s.grow()
    print("at_if", n, s.area(), q.s)


def at_try(q: Sq) -> None:
    try:
        s: Shape = q  # tpyc: ok
    except ValueError:
        s = Sq(0)
    s.grow()
    try:
        t: Shape = Sq(4)  # tpyc: ok
    except ValueError:
        t = q
    t.grow()
    print("at_try", s.area(), q.s, t.area())


def at_while(q: Sq) -> None:
    while True:
        s: Shape = q  # tpyc: ok
        t: Shape = Sq(4)  # tpyc: ok
        break
    s.grow()
    t.grow()
    print("at_while", s.area(), q.s, t.area())


def at_with(q: Sq) -> None:
    with Ctx():
        s: Shape = q  # tpyc: ok
        t: Shape = Sq(4)  # tpyc: ok
    s.grow()
    t.grow()
    print("at_with", s.area(), q.s, t.area())


def at_for(q: Sq) -> None:
    for _i in range(1):
        s: Shape = q  # tpyc: ok
        t: Shape = Sq(4)  # tpyc: ok
    s.grow()
    t.grow()
    print("at_for", s.area(), q.s, t.area())


# block-local: declared and used inside an if and a loop body, lvalue and
# rvalue
def block_local(q: Sq, c: bool, k: int32) -> None:
    if c:
        s: Shape = q  # tpyc: ok
        s.grow()
        print("block_local", s.area(), q.s)
    if c:
        r: Shape = Sq(k)  # tpyc: ok
        r.grow()
        print("block_local", r.area())
    for _i in range(2):
        t: Shape = q  # tpyc: ok
        t.grow()
        print("block_local", t.area(), q.s)


# block-local escape: an outer name keeps a protocol local declared in an if
# body, whose slot outlives the block (a loop body's is refused,
# BUGS.md#dyn-protocol-escape-hoisted-decl)
def block_escape(q: Sq, c: bool) -> None:
    t: Shape = Sq(100)
    if c:
        s: Shape = q  # tpyc: ok
        t = s
    u: Shape = Sq(100)
    if c:
        r: Shape = Sq(5)  # tpyc: ok
        u = r
    q.grow()
    t.grow()
    u.grow()
    print("block_escape", t.area(), u.area(), q.s)


def main() -> None:
    at_if(Sq(2), 1)
    at_if(Sq(2), 0)
    at_try(Sq(2))
    at_while(Sq(2))
    at_with(Sq(2))
    at_for(Sq(2))
    block_local(Sq(2), True, 4)
    block_escape(Sq(2), True)
