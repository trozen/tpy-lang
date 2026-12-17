# Shared fixtures: a copyable reference class, a @nocopy one and the sinks
# the sections hand them to.
from tpy import Own, int32, nocopy, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def show(tag: str, x: readonly[A]) -> None:
    print(tag, x.v)


SINK: list[A] = []


def take(x: Own[A]) -> int32:
    SINK.append(x)
    return SINK[-1].v


def peek(x: readonly[A]) -> int32:
    return x.v


def peekn(x: readonly[N]) -> int32:
    return x.n


def taken(x: Own[N]) -> int32:
    return x.n


def keep(x: Own[readonly[A]]) -> int32:
    return peek(x)


def keepn(x: Own[readonly[N]]) -> int32:
    return peekn(x)


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


def mkn(n: int32) -> Own[readonly[N]]:
    return N(n)


def mko(v: int32, present: bool) -> Own[readonly[A] | None]:
    if present:
        return A(v)
    return None


def mklist(v: int32) -> Own[readonly[list[A]]]:
    return [A(v), A(v + 1)]


# A class whose `__copy__` changes the value, so the output counts copies.
class H:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["H"]:
        return H(self.v + 100)


def mkh(v: int32) -> Own[readonly[H]]:
    return H(v)


def takeh(x: Own[H]) -> int32:  # tpyc: warning(/never consumed/)
    return x.v
