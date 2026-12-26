# The same for the elements of a container, an iterator or a tuple.
from typing import Iterator
from tpy import Own, int32


class P:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __eq__(self, other: "P") -> bool:
        return self.v == other.v


def pairs() -> Iterator[tuple[int32, tuple[int32, Own[P]]]]:
    yield (1, (2, P(3)))


def loop_target() -> int32:
    n = 0
    # tpyc: copy_gap(head-nested-own-leaf-copies, unplaced, tuple[int32, P] for TpyTupleUnpack.unpack at 1)
    for _i, pair in pairs():
        n += pair[1].v
    return n


def needle(p: P, ts: list[tuple[int32, P]]) -> bool:
    return (1, p) in ts  # tpyc: copy_gap(tuple-needle-copies-member, unplaced, P for no place)


def bump(ps: list[Own[P]]) -> None:
    ps[0].v += 1


def own_elements() -> int32:
    ps: list[P] = []
    ps.append(P(1))
    # tpyc: warning(/copies P elements/) copy_gap(own-element-list-param-false-copy-warning, missing, TpyCall.param 0)
    bump(ps)
    return ps[0].v


def main() -> None:
    print("loop", loop_target())
    ts: list[tuple[int32, P]] = []
    ts.append((1, P(1)))
    print("needle", needle(P(1), ts))
    print("own elements", own_elements())
