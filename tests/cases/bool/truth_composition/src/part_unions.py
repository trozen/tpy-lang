# The truth of a union: its active member's, each member read at its slot
# in the declared union, inside an Any box too.
from typing import Any
from tpy import Own, Ptr, int32


class A:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v

    def __eq__(self, other: "A") -> bool:
        return self.v == other.v


class B:
    def __len__(self) -> int:
        return 0


def narrowed(x: A | B | None) -> str:
    if x is not None:
        # the None member narrowed away: A and B keep their declared slots
        if x:  # tpyc: ok
            return "T"
        return "F"
    return "none"


def boxed_param(u: A | B) -> bool:
    # a borrowed union boxed as it is held
    a: Any = u  # tpyc: ok
    return bool(a)


def boxed_local(f: bool) -> bool:
    u: A | B = A(True)
    if not f:
        u = B()
    a: Any = u  # tpyc: ok
    return bool(a)


class C:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v

    def __eq__(self, other: "C") -> bool:
        return self.v == other.v


def boxed_own(u: Own[A | C]) -> Own[A | C]:
    # an owned union is boxed as it is stored: the callback takes that form
    a: Any = u  # tpyc: ok
    print("union boxed own", bool(a))
    return u


def mk_own(f: bool) -> Own[A | C]:
    if f:
        return A(False)
    return C(True)


def narrowed_sub(x: A | Ptr[C] | int32) -> bool:
    if not isinstance(x, A):
        # a value-only sub-union of a pointer variant: read as declared
        return bool(x)  # tpyc: ok
    else:
        return False


def scalar_member() -> int32:
    # a builtin member answers by its own truth: 0 is false
    u: A | int32 = 0
    r = 0
    if u:  # tpyc: ok
        r += 1
    u = A(True)
    if u:
        r += 10
    return r


def boxed_tuple(xs: list[A | tuple[int32, int32]]) -> Own[list[int32]]:
    out: list[int32] = []
    for u in xs:
        # a tuple member answers by its own truth (the runtime's)
        a: Any = u  # tpyc: ok
        out.append(1 if a else 0)
    return out


def main() -> None:
    print("union narrowed", narrowed(A(True)), narrowed(A(False)),
          narrowed(B()), narrowed(None))
    print("union boxed", boxed_param(A(True)), boxed_param(B()),
          boxed_local(True), boxed_local(False))
    # (a tuple element is not built into such a list yet; the arm is pinned)
    xs: list[A | tuple[int32, int32]] = [A(False), A(True)]
    print("union boxed tuple", boxed_tuple(xs))
    kept = boxed_own(mk_own(True))
    kept = boxed_own(mk_own(False))
    print("union scalar member", scalar_member())
    z: int32 = 0
    n: int32 = 3
    print("union narrowed sub", narrowed_sub(z), narrowed_sub(n),
          narrowed_sub(A(True)))
