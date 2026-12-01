# Base-qualified calls whose C++ is pinned: a narrowed `self` in a @dynamic hierarchy (the receiver
# stays the un-narrowed `this`), a user operator dunder (the member, never the operator) and a
# static target (stays a free call with its `this->Base::` prefix).
from typing import Protocol

from tpy import dynamic, readonly


@dynamic
class Named(Protocol):
    def name(self) -> str: ...


class Root(Named):
    def __init__(self, n: int) -> None:
        self.n = n

    def name(self) -> str:
        return "root"


class Dog(Root):
    def name(self) -> str:
        return "dog"

    # narrowed self: `this->Root::name()`, not the narrowed cast pointer; a @dynamic hierarchy
    # publishes no callee, as for `self.name()`
    def probe(self) -> str:  # tpyc: mir(uncovered /unsupported expression/)
        if isinstance(self, Puppy):
            return super().name() + "/" + Root.name(self)
        return "?"


class Puppy(Dog):
    pass


class V:
    def __init__(self, x: int) -> None:
        self.x = x

    def __lt__(self, o: readonly["V"]) -> bool:
        return self.x < o.x

    @staticmethod
    def stat(k: int) -> int:
        return k * 2

    @classmethod
    def cm(cls, k: int) -> int:
        return k + 1


class W(V):  # tpyc: warning(/Method 'W.__lt__' hides 'V.__lt__'/)  # expected static-dispatch warning
    # operator dunder: `this->V::__lt__(o)`; its templated root publishes no callee
    def __lt__(self, o: readonly["V"]) -> bool:  # tpyc: mir(uncovered /unsupported expression/)
        return not (super().__lt__(o) and V.__lt__(self, o))

    # static target: `this->V::stat(...)` / `V::stat(...)`, a free call MIR does not resolve
    def doubled(self) -> int:  # tpyc: mir(uncovered /call needs resolved ordinary callee/)
        return super().stat(self.x) + V.stat(1)

    # classmethod target: stays a prefixed free call, `this->V::cm(...)` / `V::cm(...)`
    def bumped(self) -> int:  # tpyc: mir(uncovered /call needs resolved ordinary callee/)
        return super().cm(self.x) + V.cm(1)


class Outer:
    class Inner:
        def __init__(self, x: int) -> None:
            self.x = x

        def value(self) -> int:
            return self.x

    class Pair[T]:
        def __init__(self, v: T) -> None:
            # storing a type parameter may copy, which TPy shows
            self.v = v  # tpyc: warning(/may copy T into field/)

        def m(self) -> T:
            return self.v


# nested base: the qualifier names it through its enclosing class, `this->Outer::Inner::value()`
class Leaf(Outer.Inner):
    def doubled_value(self) -> int:  # tpyc: mir(covered)
        return super().value() + Outer.Inner.value(self)


# nested generic base: `this->Outer::Pair<...>::m()`
class Twin[T](Outer.Pair[T]):
    def via_super(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return super().m()

    def via_base(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return Outer.Pair.m(self)


def main() -> None:
    print("narrowed:", Puppy(1).probe(), Dog(2).probe())
    # `<` on two `W`s passes the right operand as a `V`: the conservative type-level warning
    # that an override would be lost through `o`; no call goes through `o` here, so no divergence
    print("dunder:", W(3) < W(4), W(4) < W(3))  # tpyc: warning(/'W' passed as 'V'/)
    print("static:", W(3).doubled())
    print("classmethod:", W(3).bumped())
    print("nested:", Leaf(7).doubled_value())
    tw = Twin(4)
    print("nested generic:", tw.via_super(), tw.via_base())
