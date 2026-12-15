# Types the hoist-form sections share.
from tpy import int32, Own
from tpy.atomic import Atomic


class P:
    def __init__(self, v: int32) -> None:
        self.v = v


# A record holding an Atomic: movable, and (in C++) only move-assignable
# through the runtime's move-assignment.
class AH:
    a: Atomic[int32]

    def __init__(self, v: int32) -> None:
        self.a = Atomic(v)


class Box2[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item


def make_pair(a: int32) -> tuple[Own[P], Own[P]]:
    return (P(a), P(a + 1))


def make_mixed(a: int32) -> tuple[Own[P], int32]:
    return (P(a), a * 10)


def make_list(a: int32) -> tuple[Own[list[int32]], int32]:
    return ([a * 3], a)


def make_dict(a: int32) -> tuple[Own[dict[int32, int32]], int32]:
    return ({1: a}, a)


def make_set(a: int32) -> tuple[Own[set[int32]], int32]:
    return ({a}, a + 1)


class CM:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __enter__(self) -> Own[P]:
        return P(self.v)

    def __exit__(self, et, ev, tb) -> None:
        print("exit", self.v)


class LendCM:
    p: P

    def __init__(self, v: int32) -> None:
        self.p = P(v)

    def __enter__(self) -> P:
        return self.p

    def __exit__(self, et, ev, tb) -> None:
        print("lend exit", self.p.v)

