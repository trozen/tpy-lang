# A None test through two plain links and through a narrowed Optional link,
# a walrus re-bound over a nested Optional field in a generator loop, and a
# walrus binding a record field through a plain link.
from typing import Iterator
from tpy import int32, Own


class Value:
    value: int32 | None

    def __init__(self, v: int32 | None) -> None:
        self.value = v


class Outer:
    inner: Value

    def __init__(self, inner: Own[Value]) -> None:
        self.inner = inner


class Top:
    outer: Outer

    def __init__(self, o: Own[Outer]) -> None:
        self.outer = o


class OptTop:
    inner: Value | None

    def __init__(self, i: Own[Value]) -> None:
        self.inner = i


def two_link_none_test(t: Top) -> int32:
    # The None test and the narrowed read through two plain links.
    if t.outer.inner.value is not None:  # tpyc: ok
        return t.outer.inner.value
    return 0


def optional_intermediate(t: OptTop) -> int32:
    # The leaf's None test right after the link's, in one condition.
    if t.inner is not None and t.inner.value is not None:  # tpyc: ok
        return t.inner.value
    return 0


class Node:
    def __init__(self, v: int32) -> None:
        self.v = v


class Slot:
    item: Node | None

    def __init__(self, n: Own[Node]) -> None:
        self.item = n


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


class Mid:
    slot: Slot
    inner: Rec

    def __init__(self) -> None:
        self.slot = Slot(Node(5))
        self.inner = Rec(1)

    def g(self) -> Iterator[int32]:
        yield -1
        i = 0
        while i < 2:
            # The walrus over a nested Optional field re-binds in the frame
            # after each resume; the write through it shows in the owner.
            if (p := self.slot.item) is not None:  # tpyc: ok
                yield p.v
                p.v += 1
            else:
                yield -2
            i += 1


class Holder:
    mid: Mid

    def __init__(self) -> None:
        self.mid = Mid()


def walrus_alias(h: Holder) -> int32:
    # A walrus binding a record field through a plain link aliases it.
    if (q := h.mid.inner).n > 0:  # tpyc: ok
        q.n += 1
        return h.mid.inner.n
    return 0


def main() -> None:
    print("two_link", two_link_none_test(Top(Outer(Value(5)))),
          two_link_none_test(Top(Outer(Value(None)))))
    print("opt_intermediate", optional_intermediate(OptTop(Value(6))))
    m = Mid()
    # The two loop iterations see different nodes: none, then one installed
    # while the generator is suspended.
    m.slot.item = None
    for u in m.g():
        print("gen_walrus", u)
        if u == -2:
            m.slot.item = Node(9)
    if m.slot.item is not None:
        print("gen_walrus", m.slot.item.v)
    print("walrus_alias", walrus_alias(Holder()))
