# A union's truth is its active member's, each member tested as itself:
# a member's own dunder, a builtin member's own test, a None member false.
from enum import Enum
from tpy import Own, char, int32, readonly


class A:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v


class E:
    def __init__(self, k: int32) -> None:
        self.k = k

    def __len__(self) -> int32:
        return self.k


class Box[T]:
    def __init__(self, v: T, on: bool) -> None:
        # an open T may be a reference type, which the field copies
        self.v = v  # tpyc: warning(/may copy T into field/)
        self.on = on

    def __bool__(self) -> bool:
        return self.on


class Color(Enum):
    RED = 1


type Tree = A | list[Tree]


def mk(v: bool) -> Own[A | E]:
    if v:
        return A(True)
    return E(0)


def elements(us: list[A | E]) -> None:
    # stored union elements, the callee's test of each element
    print("union any", any(us), all(us), len(list(filter(None, us))))  # tpyc: warning(/copies A \| E elements/)
    print("union elem", 1 if us[0] else 0, bool(us[1]))  # tpyc: ok


def readonly_param(u: readonly[E | Box[int32]]) -> bool:
    # a readonly union's members are tested at readonly access
    return not u


def members(c: Color | A, g: Box[int32] | Box[str], o: A | E | None) -> None:
    # an enum member, one generic class at two instantiations, a None member
    print("union kinds", bool(c), bool(g), bool(o))  # tpyc: ok


def recursive(ts: list[Tree]) -> None:
    # a recursive union's member tests
    print("union recursive", any(ts), bool(ts[0]))  # tpyc: ok


def with_char(u: A | char) -> bool:
    # a char member is a one-character str: true
    return bool(u)  # tpyc: ok


def main() -> None:
    print("union char", with_char(char("x")), with_char(A(False)))
    us: list[A | E] = [A(False), E(2)]
    elements(us)
    # a call result read once, then tested by its member
    print("union call", 1 if mk(True) else 0, bool(mk(False)))  # tpyc: ok
    print("union readonly", readonly_param(E(0)), readonly_param(Box[int32](1, True)))
    members(Color.RED, Box[str]("s", False), None)
    members(A(False), Box[int32](1, True), E(3))
    ts: list[Tree] = [A(False), [A(True)]]
    recursive(ts)
