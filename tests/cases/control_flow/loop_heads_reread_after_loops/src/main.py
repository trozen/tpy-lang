# Reads after sequential for heads that bind one name keep compiling where
# the variable the read sees is provably bound on every path.
from typing import Iterator

from tpy import int32


def unpack(e: list[tuple[int32, int32]]) -> None:
    for a, b in [(1, 2), (3, 4)]:
        pass
    for a, b in e:
        pass
    # Unpack heads over an empty list: the earlier head's values remain.
    print("unpack", a, b)  # tpyc: ok


def store_after(xs: list[int32]) -> None:
    for v in [1, 2, 3]:
        pass
    for v in xs:
        pass
    v = 9
    # A plain store after the loops binds v on every path.
    print("store_after", v)  # tpyc: ok


def single() -> None:
    for v in [1, 2, 3]:
        pass
    # One provable loop.
    print("single", v)  # tpyc: ok


def both_provable() -> None:
    for v in [1, 2, 3]:
        pass
    for v in [4, 5]:
        pass
    # The later head runs provably.
    print("both_provable", v)  # tpyc: ok


def second_provable(xs: list[int32]) -> None:
    for v in xs:
        pass
    for v in [4, 5]:
        pass
    # Only the later head is provable, and it is the one the read sees.
    print("second_provable", v)  # tpyc: ok


def body_first(xs: list[int32]) -> None:
    for k in [1]:
        v = 5
    for v in xs:
        pass
    # A provable loop body bound v before the head over an empty list.
    print("body_first", v)  # tpyc: ok


def three(xs: list[int32]) -> None:
    for v in [1, 2, 3]:
        pass
    for v in xs:
        pass
    for v in [8]:
        pass
    # The last of three heads is provable.
    print("three", v)  # tpyc: ok


def assigned_before(xs: list[int32]) -> None:
    v = 0
    for v in [1, 2, 3]:
        pass
    for v in xs:
        pass
    # Assigned before both loops.
    print("assigned_before", v)  # tpyc: ok


def body_provable() -> None:
    for v in [1, 2, 3]:
        pass
    for k in [5]:
        v = k
    # A provable loop body binds v after the head.
    print("body_provable", v)  # tpyc: ok


def nested_read(xs: list[int32], c: bool) -> None:
    for v in xs:
        pass
    for v in [4, 5]:
        pass
    if c:
        # A read nested in a block after the provable later loop.
        print("nested_read", v)  # tpyc: ok


def nested_second(xs: list[int32], c: bool) -> None:
    for v in [1, 2]:
        pass
    if c:
        for v in xs:
            pass
        for v in [7, 8]:
            pass
        # A provable later loop inside the if, read inside the same if.
        print("nested_second", v)  # tpyc: ok


class Holder:
    def second_provable(self, xs: list[int32]) -> None:
        for v in xs:
            pass
        for v in [4, 5]:
            pass
        # Method position: only the later head is provable.
        print("method", v)  # tpyc: ok


def gen_second_provable(xs: list[int32]) -> Iterator[int32]:
    for v in xs:
        pass
    for v in range(4, 6):
        pass
    # Generator position: only the later head is provable.
    yield v  # tpyc: ok


def both_arms_assigned(c: bool) -> None:
    # The workaround for a head in each if arm: bind s before the if.
    s = ""
    if c:
        for s in ["a"]:
            pass
    else:
        for s in ["b"]:
            pass
    print("both_arms_assigned", s)  # tpyc: ok


def main() -> None:
    unpack([])
    unpack([(5, 6)])
    store_after([])
    single()
    both_provable()
    second_provable([])
    body_first([])
    three([])
    assigned_before([])
    body_provable()
    nested_read([], True)
    nested_second([], True)
    nested_second([], False)
    Holder().second_provable([])
    for g in gen_second_provable([]):
        print("generator", g)
    both_arms_assigned(True)
    both_arms_assigned(False)


main()
