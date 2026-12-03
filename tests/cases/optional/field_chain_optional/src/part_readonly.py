# A readonly receiver, and a read-only use of a mutable one: the chain
# binding takes a const pointer and the reads stay the same.
from tpy import int32, readonly
from fixtures import Holder


def ro(h: readonly[Holder]) -> int32:
    if h.o is not None:
        q = h.o.q  # tpyc: ok
        if q is not None:
            return q.v
    return 0


def ro_leaf(h: readonly[Holder]) -> int32:
    assert h.o is not None
    assert h.o.q is not None
    # The narrowed leaf of a readonly receiver stays readonly.
    q = h.o.q  # tpyc: ok
    return q.v


def peek(h: Holder) -> None:
    if h.o is not None:
        q = h.o.q  # tpyc: ok
        if q is not None:
            print("peek", q.v)


def main() -> None:
    h = Holder(6)
    print("readonly", ro(h), ro_leaf(h))
    peek(h)
