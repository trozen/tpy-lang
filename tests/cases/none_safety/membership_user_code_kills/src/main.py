# A membership test reaching a class's `__contains__` ends the enclosing
# narrowings as its explicit call does, `@pure` or not, at every param kind;
# a builtin container's lookup keeps them, even when an element's `__eq__` is
# user code (BUGS.md#membership-element-eq-keeps-narrowing).
from typing import Protocol
from tpy import int32, pure, readonly

G: int32 | None = 5


class Clearer(Protocol):
    @readonly
    def clear(self) -> bool: ...


class Needle:
    def __init__(self) -> None:
        pass

    @readonly
    def clear(self) -> bool:
        global G
        G = None
        return True

    def __eq__(self, o: "Needle") -> bool:
        global G
        G = None
        return True


class ProtoBag:
    def __init__(self) -> None:
        pass

    @pure
    def __contains__(self, c: Clearer) -> bool:
        return c.clear()


class RoProtoBag:
    def __init__(self) -> None:
        pass

    @pure
    def __contains__(self, c: readonly[Clearer]) -> bool:
        return c.clear()


class NeedleBag:
    def __init__(self) -> None:
        pass

    @pure
    def __contains__(self, c: Needle) -> bool:
        return c.clear()


class PlainBag:
    def __init__(self) -> None:
        pass

    def __contains__(self, c: Clearer) -> bool:
        return c.clear()


def protocol(c: Needle, b: ProtoBag) -> None:
    if G is not None:
        if c not in b:  # the @pure body runs the needle's `clear`
            pass
        v = G + 1  # tpyc: warning(/Potential None access/)
        print("protocol", v)


def readonly_protocol(c: Needle, b: RoProtoBag) -> None:
    if G is not None:
        if c in b:
            v = G + 1  # tpyc: warning(/Potential None access/)
            print("readonly protocol", v)


def concrete(c: Needle, b: NeedleBag) -> None:
    if G is not None:
        hit = c in b  # the test as a value, not a condition
        v = G + 1  # tpyc: warning(/Potential None access/)
        print("concrete", hit, v)


def undecorated(c: Needle, b: PlainBag) -> None:
    if G is not None and c in b:
        v = G + 1  # tpyc: warning(/Potential None access/)
        print("undecorated", v)


# Not run: the read below is unchecked although `Needle.__eq__` clears `G`.
def element_eq(c: Needle, xs: list[Needle]) -> None:
    if G is not None:
        # each element compare runs `Needle.__eq__`, which the test does not
        # see (BUGS.md#membership-element-eq-keeps-narrowing)
        if c in xs:
            v = G + 1  # tpyc: ok
            print("element eq", v)


def everyday(x: int32 | None, n: int32, k: str, d: dict[str, Needle],
             xs: list[int32], t: tuple[int32, int32],
             ts: list[tuple[int32, int32]]) -> None:
    if x is not None:
        # builtin lookups over values running no user code keep the narrowing
        hit = k in d
        hit = n in xs or hit
        hit = "a" in k or hit
        hit = n in (1, 2) or hit
        hit = t in ts or hit
        hit = b"a" in [b"a"] or hit
        hit = k in "abc" or hit
        print("everyday", hit, x + 1)  # tpyc: ok




def main() -> None:
    global G
    c = Needle()
    for i in range(4):
        G = 5
        try:
            if i == 0:
                protocol(c, ProtoBag())
            elif i == 1:
                readonly_protocol(c, RoProtoBag())
            elif i == 2:
                concrete(c, NeedleBag())
            else:
                undecorated(c, PlainBag())
        except TypeError:
            print("section", i, "raised")
    everyday(1, 1, "a", {"a": Needle()}, [1], (1, 2), [(1, 2)])


main()
