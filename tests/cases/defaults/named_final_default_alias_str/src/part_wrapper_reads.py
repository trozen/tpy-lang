# A scalar read at a recursive alias slot builds a wrapper of its own: a
# field chain through a borrowed parameter, a subscript, and a source the
# callee writes while it holds the wrapper.
from tpy import int32
from consts import N
from part_wrapper import Holder, Inner, leaf_count


def value_of(t: N) -> int32:
    if isinstance(t, list):
        return -1
    return t


def use(h: Holder) -> None:
    # The subject: a field chain reached through a borrowed parameter.
    print("param chain", leaf_count(h.inner.n), h.inner.n)  # tpyc: ok


def write_then_read(t: N, xs: list[int32], h: Holder) -> int32:
    # Both sources are written while the wrapper built from them is held.
    xs[0] = 99
    h.inner.n = 77
    return value_of(t)


def main() -> None:
    use(Holder(Inner(5)))
    ns: list[int32] = [4, 6]
    # The subject: a subscript read builds the wrapper.
    print("subscript", leaf_count(ns[0]), ns[0])  # tpyc: ok
    # The callee sees the values passed, not its own later writes, as CPython.
    seen = write_then_read(ns[0], ns, Holder(Inner(1)))  # tpyc: ok
    print("written elem", seen, ns[0])
    h = Holder(Inner(5))
    seen = write_then_read(h.inner.n, [0], h)  # tpyc: ok
    print("written field", seen, h.inner.n)
