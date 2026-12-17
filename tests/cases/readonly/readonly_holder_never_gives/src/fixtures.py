# Shared fixtures: a copyable reference class whose owning sinks mutate
# what they receive, so a copy of a readonly object shows in the output,
# and one whose `__copy__` says when it runs.
from tpy import Own, int32, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def show(tag: str, x: readonly[A]) -> None:
    print(tag, x.v)


SINK: list[A] = []


# Binding `x.v` to a local keeps `x` from moving at its last use, so the
# append copies it (BUGS.md#value-field-read-demotes-own-last-use).
def take(x: Own[A]) -> int32:  # tpyc: warning(/never consumed/)
    x.v += 100
    v = x.v
    SINK.append(x)  # tpyc: warning(/copies A into owned storage/)
    return v


def keep(x: Own[readonly[A]]) -> None:
    show("keep", x)


def mk(v: int32) -> Own[readonly[A]]:
    return A(v)


class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["C"]:
        print("copy hook", self.v)
        return C(self.v + 1000)


def takec(x: Own[C]) -> int32:  # tpyc: warning(/never consumed/)
    return x.v


def mkc(v: int32) -> Own[readonly[C]]:
    return C(v)


def mko(v: int32, present: bool) -> Own[readonly[A] | None]:
    if present:
        return A(v)
    return None
