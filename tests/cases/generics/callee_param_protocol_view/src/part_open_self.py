# A requirement whose `Self` is an open receiver is bound at each call's
# receiver, never at another generic's equal-named binder.
from tpy import Own, int32
from part_open_self_api import HasB, Peer, plain_peer, via_a


def ident[A](x: A) -> A:
    return x


class Runner[T: Peer]:
    def __init__(self) -> None:
        pass

    def forwarded(self, x: T) -> int32:
        y = ident(x)
        # A forwarded `T` receiver at `T = Own[Node]`: `None` at the
        # `Self | None` slot is the pointer `Node.peer` takes, not the
        # imported `plain_peer`'s binding of `T`.
        return y.peer(None)  # tpyc: ok


class Node:
    def __init__(self) -> None:
        pass

    def peer(self, other: "Node | None") -> int32:
        return 7 if other is None else 0


def via_b[T: HasB](x: T) -> int32:
    # Same binder name as `via_a`'s, an unrelated bound inheriting the same
    # `Self`-returning requirement: `x.me()` is a `HasB`.
    y = x.me()
    return y.bbb()  # tpyc: ok


class AB:
    def __init__(self) -> None:
        pass

    def me(self) -> "AB":
        return self

    def aaa(self) -> int32:
        return 1

    def bbb(self) -> int32:
        return 2


def main() -> None:
    n = Node()
    print("open self:", plain_peer(n), Runner[Own[Node]]().forwarded(Node()))
    ab = AB()
    print("self binders:", via_a(ab), via_b(ab))
