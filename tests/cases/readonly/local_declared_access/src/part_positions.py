# A declared readonly local in try/finally, an @error_return body, a closure,
# a match arm and an implicitly readonly dunder; owned readonly names' last-use
# copies and readonly method variants.
from tpy import Own, ReturnException, error_return, int32, readonly
from tplib import Box

from fixtures import A, Pair, take


class Node:
    n: int32
    next: "Box[Node] | None"

    def __init__(self, n: int32, nxt: "Own[Box[Node] | None]") -> None:
        self.n = n
        self.next = nxt


class Chain:
    head: Node | None

    def __init__(self, head: Own[Node | None]) -> None:
        self.head = head

    def __len__(self) -> int32:
        # dunder (readonly `self`): the unannotated cursor takes the field's
        # access.
        cur = self.head  # tpyc: ok
        k = 0
        while cur is not None:
            k += 1
            nxt = cur.next
            if nxt is not None:
                cur = nxt.get()
            else:
                cur = None
        return k


class DeclaredChain:
    head: Node | None

    def __init__(self, head: Own[Node | None]) -> None:
        self.head = head

    def __len__(self) -> int32:
        # dunder: the cursor declared in the readonly spelling.
        cur: readonly[Node] | None = self.head  # tpyc: ok
        k = 0
        while cur is not None:
            k += 1
            nxt = cur.next
            if nxt is not None:
                cur = nxt.get()
            else:
                cur = None
        return k


class Stop(Exception, ReturnException):
    pass


def try_finally(ro: readonly[A], m: A) -> None:
    # try/finally: bound in the try, read in the finally.
    p: readonly[A] = ro
    try:
        p = m  # tpyc: ok
    finally:
        m.n += 1
        print("try_finally", p.n)


@error_return(Stop)
def checked(ro: readonly[A], m: A, c: bool, owner: A) -> int32:
    # @error_return body (`owner` is the object `ro` lends).
    p: readonly[A] | None = m  # tpyc: ok
    if c:
        raise Stop
    p = ro
    owner.n += 10
    return p.n if p is not None else -1


def closure(ro: readonly[A], m: A, owner: A) -> None:
    # closure: a declared readonly local inside a nested function.
    def inner(c: bool) -> int32:
        p: readonly[A] = m  # tpyc: ok
        if c:
            p = ro
        m.n += 1
        owner.n += 10
        return p.n
    print("closure", inner(False), inner(True))


def match_arm(ro: readonly[A], m: A, k: int32, owner: A) -> None:
    # match arm body: the local is declared and bound inside one case.
    match k:
        case 1:
            p: readonly[A] = m  # tpyc: ok
            p = ro
            owner.n += 10
            print("match_arm", p.n)
        case _:
            print("match_arm", -1)


def mk_ro_opt() -> Own[readonly[A] | None]:
    return A(7)


# An owned readonly Optional never gives its payload away: its last use into
# an owning sink copies it, warned, through the local's `const A*`.
def owned_moves(c: bool) -> None:
    p: readonly[A] | None = A(1)
    if p is not None:
        print("move_take", take(p))  # tpyc: warning(/copies A into owned storage/)
    xs: list[A] = []
    a: readonly[A] | None = A(2)
    if a is not None:
        xs.append(a)  # tpyc: warning(/copies A into owned storage/)
    xs[0].n += 1
    print("move_append", xs[0].n)
    # rebound to a second fresh value: the copy takes the one it holds.
    r: readonly[A] | None = A(4)
    if c:
        r = A(5)
    if r is not None:
        print("move_two_slot", take(r))  # tpyc: warning(/copies A into owned storage/)
    # unannotated, readonly by its owned call result.
    u = mk_ro_opt()
    if u is not None:
        print("move_unannot", take(u))  # tpyc: warning(/copies A into owned storage/)


def owned_return() -> Own[A]:
    p: readonly[A] | None = A(3)
    if p is not None:
        return p  # tpyc: warning(/copies A into owned storage/)
    return A(0)


# A plain owned readonly local copies at its last use.
def owned_plain_move() -> None:
    p: readonly[A] = A(1)
    print("move_plain", take(p))  # tpyc: warning(/copies A into owned storage/)


def mk_a_pair(i: int32) -> tuple[Own[A], int32]:
    return (A(i), i)


# Every binding fresh -- an unpack's owned element, a declaration in each arm
# or in a loop body: the last use copies the object the local points at.
def owned_block_moves(c: bool) -> None:
    w: readonly[A] = A(1)
    if c:
        # rebinds `w` to the element the unpack takes over.
        w, k = mk_a_pair(5)
    print("move_unpack", take(w))  # tpyc: warning(/copies A into owned storage/)
    if c:
        p: readonly[A] = A(3)
    else:
        p = A(4)
    print("move_arms", take(p))  # tpyc: warning(/copies A into owned storage/)
    for i in range(2):
        q: readonly[A] = A(i)
    print("move_loop", take(q))  # tpyc: warning(/copies A into owned storage/)


# Bound fresh on only some paths: a None-seeded Optional copies only when its
# None test finds the arm's object; a name declared in one arm copies where
# that arm reached the read (the other returns first).
def owned_one_arm(c: bool) -> int32:
    p: readonly[A] | None = None
    if c:
        p = A(1)
    if p is not None:
        print("move_none_seeded", take(p))  # tpyc: warning(/copies A into owned storage/)
    else:
        print("move_none_seeded", -1)
    if c:
        q: readonly[A] = A(2)
    else:
        return -2
    return take(q)  # tpyc: warning(/copies A into owned storage/)


def keep(x: Own[A], out: list[A]) -> None:
    out.append(x)


# Bound fresh on one arm and to the caller's object on the other: the last
# use into an owning sink copies, warned, never moves.
def mixed_sink(ro: readonly[A], c: bool, out: list[A]) -> None:
    p: readonly[A] = A(1)
    if c:
        p = ro
    keep(p, out)  # tpyc: warning(/copies A into owned storage/)


def mk_pair_t() -> Own[readonly[tuple[Pair, int32]]]:
    return (Pair(), 1)


def ident(t: tuple[Pair, int32]) -> tuple[Pair, int32]:
    return t


# Owned readonly receivers run the readonly variant of a subscript, an `in`
# test and a method: a local, an owned tuple's element, and a readonly tuple
# local bound from a call (whose elements are the caller's; its element is not
# subscripted: BUGS.md#tuple-ref-element-record-subscript-indexes-pointer). A
# call or `in` is the name's last read
# (BUGS.md#owned-readonly-name-reread-call-refused).
def const_pins(k: int32, mt: tuple[Pair, int32]) -> None:
    p: readonly[Pair] = Pair()
    e = p[k]  # tpyc: ok
    print("pin_local", e, k in p)  # tpyc: ok
    q: readonly[Pair] = Pair()
    print("pin_method", q.m(k))  # tpyc: ok
    t = mk_pair_t()
    e = t[0][k]  # tpyc: ok
    print("pin_tuple", e, t[0].m(k))  # tpyc: ok
    u: readonly[tuple[Pair, int32]] = ident(mt)
    print("pin_call_tuple", u[0].m(k), k in u[0], mt[0].n)  # tpyc: ok


def main() -> None:
    ro = A(1)
    m = A(2)
    owned_moves(False)
    owned_moves(True)
    owned_plain_move()
    owned_block_moves(False)
    owned_block_moves(True)
    bound = owned_one_arm(True)
    unbound = owned_one_arm(False)
    print("move_one_arm", bound, unbound)
    out: list[A] = []
    mixed_sink(ro, False, out)
    mixed_sink(ro, True, out)
    print("mixed_sink", out[0].n, out[1].n)
    const_pins(1, (Pair(), 1))
    print("move_return", owned_return().n)
    try_finally(ro, m)
    try:
        print("error_return", checked(ro, m, False, ro))
    except Stop:
        print("error_return", "raised")
    try:
        checked(ro, m, True, ro)
    except Stop:
        print("error_return", "raised")
    closure(ro, m, ro)
    match_arm(ro, m, 1, ro)
    match_arm(ro, m, 2, ro)
    print("dunder", len(Chain(Node(1, Box(Node(2, None))))),
          len(DeclaredChain(Node(1, Box(Node(2, None))))))

