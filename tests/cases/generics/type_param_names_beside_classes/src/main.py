# Type parameter names the collision refusal leaves alone: a structural
# protocol the class implements, and a nested class of an unrelated imported
# class that shares a dotted name with a local class, also from a sibling
# private submodule
# (BUGS.md#int-tparam-hidden-by-inherited-member).
from typing import Protocol

from tpy import Own, int32

from library import Base as Foreign  # its nested `Base.N` must not count for the local `Base`
import tpkg._b


class HasName(Protocol):
    def name(self) -> str: ...


class Named(Protocol):
    def name(self) -> str: ...


class Dog:
    def name(self) -> str:
        return "dog"


class Impl(Named):
    def name(self) -> str:
        return "impl"


# A type parameter named like a structural protocol of the class.
class Holder[Named: HasName](Impl):  # tpyc: ok
    def __init__(self, v: Own[Named]) -> None:
        self.v = v

    def get(self) -> str:
        return self.v.name()


class Base:
    pass


# `library.Base.N` is not a member of this module's `Base`.
class Box[N](Base):  # tpyc: ok
    def get(self, v: N) -> N:
        return v


def main() -> None:
    print("structural protocol:", Holder[Dog](Dog()).get())
    print("unrelated nested class:", Box[int32]().get(7))
    tpkg._b.main()


main()
