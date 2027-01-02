# At a loop entry a store runs a setter when the receiver's class, or a subclass
# it may be narrowed to, has one; an unrelated class's setter does not count.
from typing import Protocol
from tpy import dynamic, int32, Ptr
from tplib.box import Box
from fixtures import B, C, mk_clear


class Unrelated:
    """`p` and `q` are properties here."""
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: int32) -> None:
        pass

    @property
    def q(self) -> int32:
        return 0

    @q.setter
    def q(self, v: int32) -> None:
        pass


class Plain:
    p: int32
    q: B
    c: C | None

    def __init__(self) -> None:
        self.p = 0
        self.q = B(0)
        self.c = C(4)


class Masked(Plain):
    """Redefines the field `q`; no `isinstance` narrows a `Plain` to it."""
    @property
    def q(self) -> int32:
        return 0

    @q.setter
    def q(self, v: B) -> None:
        v.c = None


class Other:
    pass


@dynamic
class Named(Protocol):
    def name(self) -> str: ...


class Base(Named):
    def name(self) -> str:
        return "base"


class Wipe(Base):
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        v.c = None


class Sub(Wipe):
    pass


# `Other` has no `p`, and `Unrelated` is no `Other`.
def member_field(h: Plain | Other, x: B) -> None:
    if isinstance(h, Plain) and x.c is not None:
        for _ in range(2):
            print("member field", x.c.n)  # tpyc: ok
            h.q = x  # tpyc: warning(/copies B into field/)


def member_property(h: Sub | Plain, x: B) -> None:
    if isinstance(h, Sub) and x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("member property", v)
            except AttributeError:
                print("member property None")
            h.p = x


# `Base` has no `p`; the subclass it is narrowed to inherits one.
def narrowed(h: Base, x: B) -> None:
    if isinstance(h, Sub):
        if x.c is not None:
            for _ in range(2):
                try:
                    v = x.c.n  # tpyc: warning(/None/)
                    print("narrowed", v)
                except AttributeError:
                    print("narrowed None")
                h.p = x


# Narrowed in the loop: the class is not known where the loop is entered.
def narrowed_inside(h: Base, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("narrowed inside", v)
            except AttributeError:
                print("narrowed inside None")
            if isinstance(h, Wipe):
                h.p = x


def member_inside(h: Plain | Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("member inside", v)
            except AttributeError:
                print("member inside None")
            if isinstance(h, Wipe):
                h.p = x


def masked_base(h: Plain, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            print("masked base", x.c.n)  # tpyc: ok
            h.q = x  # tpyc: warning(/copies B into field/)


def box_field(h: Box[Plain], x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            print("box field", x.c.n)  # tpyc: ok
            h.q = x  # tpyc: warning(/copies B into field/)


def box_property(h: Box[Wipe], x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("box property", v)
            except AttributeError:
                print("box property None")
            h.p = x


def pointer(h: Ptr[Plain]) -> None:
    if h.c is not None:
        for i in range(2):
            print("pointer", h.c.n)  # tpyc: ok
            h.p = i


# The class of `w` is not known at the entry, nor named in this module.
def imported(x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("imported", v)
            except AttributeError:
                print("imported None")
            w = mk_clear()
            w.q = x


def main() -> None:
    member_field(Plain(), B(1))
    member_property(Sub(), B(1))
    narrowed(Sub(), B(1))
    narrowed_inside(Wipe(), B(1))
    member_inside(Wipe(), B(1))
    masked_base(Plain(), B(1))
    box_field(Box(Plain()), B(1))
    box_property(Box(Wipe()), B(1))
    p = Plain()
    pointer(p)
    imported(B(1))
