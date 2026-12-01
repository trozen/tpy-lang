# Every spelling of a binding behaves as its TPy twin; only the spelling of
# the call differs. Core: a base-part call (`super().m()` / `Base.m(self)`)
# into a C++ virtual of a native base is the qualified base call for a
# member binding, undecorated or decorated, and no recursion into the
# override.
# Parts: statics, lent writes, effects, the alias, binding members
# (membership and owned arguments: binding_spellings_membership; literal
# pins: binding_spellings_pins; protocol and value record parameters:
# binding_spellings_protocols).
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Iterator
from tpy import int32
from tpy.extern import native
from part_static import main as static_main
from part_lent import main as lent_main
from part_effects import main as effects_main
from part_alias import main as alias_main
from part_members import main as members_main


@native
class Shape:
    def __init__(self) -> None: ...

    # Undecorated: a method of a native class is a binding.
    def area(self) -> int32: ...

    @native("named_area")
    def renamed(self) -> int32: ...


# Warned as hiding `Shape.area` and `Shape.renamed` though the C++ base
# dispatches virtually (BUGS.md#native-virtual-override-unmarked).
class Square(Shape):  # tpyc: warning(/hides 'Shape.area'/) warning(/hides 'Shape.renamed'/)
    def __init__(self) -> None:
        super().__init__()

    def area(self) -> int32:
        # undecorated member binding: the qualified base call
        return super().area() + 10  # tpyc: ok

    def renamed(self) -> int32:
        # renamed member binding: the qualified base call, by its C++ name
        return Shape.renamed(self) + 20  # tpyc: ok

    def areas(self) -> Iterator[int32]:
        # generator frame: the base call through the frame's receiver
        yield super().area()
        yield Shape.renamed(self)


# Warned as hiding `list.append`: a `list[int32]` reference calls the
# builtin's `push_back`, not this override, unlike Python's dispatch.
class Stack(list[int32]):  # tpyc: warning(/hides 'list.append'/)
    def append(self, x: int32) -> None:
        # a renamed member binding of a builtin base: the base part of
        # `self` as its receiver (a builtin type's C++ is no hierarchy a TPy
        # override joins)
        super().append(x + 100)  # tpyc: ok


def base_calls() -> None:
    s = Square()
    print("base: area", s.area())
    print("base: renamed", s.renamed())
    for a in s.areas():
        print("base: frame", a)
    st = Stack()
    st.append(1)
    st.append(2)
    print("base: builtin", st[0], st[1], len(st))


def main() -> None:
    base_calls()
    static_main()
    lent_main()
    effects_main()
    alias_main()
    members_main()


main()
