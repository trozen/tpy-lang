# A subclass the receiver may be narrowed to can reach a setter through its
# `__deref__`.
from typing import Protocol
from tpy import Deref, Ptr, dynamic, int32
from tplib.box import Box
from fixtures import B, C


class Parent:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        v.c = None

    @property
    def q(self) -> int32:
        return 0

    @q.setter
    def q(self, v: int32) -> None:
        pass

    @property
    def kept(self) -> int32:
        return 0

    @kept.setter
    def kept(self, v: B) -> None:
        pass


class Target(Parent):
    pass


class NoSetter:
    k: int32

    def __init__(self) -> None:
        self.k = 0


@dynamic
class Named(Protocol):
    def name(self) -> str: ...


class Base(Named):
    def name(self) -> str:
        return "base"


class Holds(Base, Deref[Target]):
    target: Target

    def __init__(self) -> None:
        self.target = Target()

    def __deref__(self) -> Target:
        return self.target


class OtherBase(Named):
    def name(self) -> str:
        return "other"


class Boxed(OtherBase, Box[Target]):
    pass


class Stores:
    kept: B

    def __init__(self) -> None:
        self.kept = B(0)


class Fields(Named):
    q: int32
    c: C | None

    def __init__(self) -> None:
        self.q = 0
        self.c = C(4)

    def name(self) -> str:
        return "fields"


class HoldsNoSetter(Fields, Deref[NoSetter]):
    target: NoSetter

    def __init__(self) -> None:
        super().__init__()
        self.target = NoSetter()

    def __deref__(self) -> NoSetter:
        return self.target


class Wrapper(Deref[Target]):
    q: int32
    c: C | None
    target: Target

    def __init__(self) -> None:
        self.q = 0
        self.c = C(5)
        self.target = Target()

    def __deref__(self) -> Target:
        return self.target


# At the entry `h` is a `Base`, which has no `p` and no `__deref__`.
def subclass(h: Base, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            if isinstance(h, Holds):
                try:
                    v = x.c.n  # tpyc: warning(/None/)
                    print("subclass", v)
                except AttributeError:
                    print("subclass None")
                h.p = x


# The `__deref__` is inherited from `Box`.
def boxed(h: OtherBase, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            if isinstance(h, Boxed):
                try:
                    v = x.c.n  # tpyc: warning(/None/)
                    print("boxed", v)
                except AttributeError:
                    print("boxed None")
                h.p = x


class Inner:
    p: int32

    def __init__(self) -> None:
        self.p = 0


class Outer(Named):
    inner: Inner

    def __init__(self) -> None:
        self.inner = Inner()

    def name(self) -> str:
        return "outer"


class Redeclares(Outer):
    inner: Target  # tpyc: warning(/shadows/)

    def __init__(self) -> None:
        super().__init__()
        self.inner = Target()


# The subclass declares the field on the way to the store with another class.
def redeclared(h: Outer, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("redeclared", v)
            except AttributeError:
                print("redeclared None")
            if isinstance(h, Redeclares):
                h.inner.p = x


def redeclared_element(hs: list[Ptr[Outer]], x: B) -> None:
    if x.c is not None:
        for h in hs:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("redeclared element", v)
            except AttributeError:
                print("redeclared element None")
            if isinstance(h, Redeclares):
                h.inner.p = x


# A plain `Box` is never narrowed to its subclass `Boxed`, which has a setter.
def not_narrowed(h: Box[Stores], x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            print("not narrowed", x.c.n)  # tpyc: ok
            h.kept = x  # tpyc: warning(/copies B into field/)


# The subclass reaches a class with no setter of that name.
def no_setter(h: Fields) -> None:
    if h.c is not None:
        for i in range(2):
            print("no setter", h.c.n)  # tpyc: ok
            h.q = i


# The wrapper's own field is stored, not the property of its target.
def own_field(h: Wrapper) -> None:
    if h.c is not None:
        for i in range(2):
            print("own field", h.c.n)  # tpyc: ok
            h.q = i


def main() -> None:
    subclass(Holds(), B(1))
    boxed(Boxed(Target()), B(1))
    r = Redeclares()
    p: Ptr[Outer] = r
    redeclared(r, B(1))
    ps: list[Ptr[Outer]] = []
    ps.append(p)
    ps.append(p)
    redeclared_element(ps, B(1))
    not_narrowed(Box(Stores()), B(1))
    no_setter(HoldsNoSetter())
    own_field(Wrapper())
