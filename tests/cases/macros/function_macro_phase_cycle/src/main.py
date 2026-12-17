# A non-cycle importer of an import cycle reads the cycle's expanded
# facts: a macro-reordered constructor's member order and a macro-rewritten
# `__enter__`'s self-borrow verdict (seen through a generator frame).
from typing import Iterator
from tpy import int32
import b
import a
from proto_a import Child, Grand


def frame_reads() -> Iterator[int32]:
    # The `with` target lends the manager's own `p` and is read after a
    # later `yield`: the frame keeps the manager alive (`__with_ctx_0`).
    with a.Manager("frame") as p:
        p.v += 1
    yield p.v
    # Writes the manager's `p`, read back.
    p.v += 10
    yield p.v


def frame_inside() -> Iterator[int32]:
    # Suspends inside the `with` body, the lent `p` read at the `yield`.
    with a.Manager("frame_inside") as p:
        yield p.v  # tpyc: ok
        # Writes the manager's `p` after the suspension, read back.
        p.v += 100
        yield p.v  # tpyc: ok


class Impl:
    def f(self) -> int32:
        return 7

    def g(self) -> int32:
        return 8

    def h(self) -> int32:
        return 9


def read_child(c: Child) -> int32:
    # `Child` has `f` from its cycle peer's `Base`, completed after `Child`
    # registered.
    return c.f()


def read_grand(c: Grand) -> int32:
    # `g` comes from `Top` through `Mid`, both completed after `Grand`
    # registered.
    return c.g() + c.h()  # tpyc: ok


def main() -> None:
    a.set_limit()
    r = a.Reordered("reordered")
    print("reordered", r.a, r.b)
    total = a.peer_total()
    print("peer", total)
    print("peer_values", b.peer_values())
    for v in frame_reads():
        print("frame", v)
    for v in frame_inside():
        print("frame_inside", v)
    print("dynamic_child", read_child(Impl()))
    print("dynamic_grand", read_grand(Impl()))
    print("builder_emit", b.emit())
    print("builder_record", a.builder_record())
    print("written_record", a.written_record())
    print("seq_total", a.seq_total())
    print("macro_generator", list(b.pair()))


main()
