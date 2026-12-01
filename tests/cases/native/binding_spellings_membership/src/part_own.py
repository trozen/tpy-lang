# An `Own[T]` argument of a binding over a reference type is `T&&` as the
# TPy twin's: the caller copies a live object and moves the copy in, so a
# binding with only `take(Node&&)` compiles and one with a `keep(Node&)`
# overload too writes no caller object. A value-type payload is passed in
# place, a `str` one copied at the caller as for the twin. Mutating after
# the call shows the caller's object stayed its own. MIR does not cover the
# moved argument temp yet (BUGS.md#mir-owned-leaf-argtemp-move).
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, int32
from tpy.extern import native


@native
class Node:
    v: int32


@native
class Sink:
    got: int32

    def __init__(self) -> None: ...

    def take(self, n: Own[Node]) -> None: ...

    @native("keep")
    def keep(self, n: Own[Node]) -> None: ...

    def take_i(self, i: Own[int32]) -> None: ...

    def take_s(self, s: Own[str]) -> None: ...


def main() -> None:
    s = Sink()
    n = Node(5)
    # `n` stays live, so the owned parameter takes the caller's copy, as
    # the TPy twin's does: the warning names that copy
    s.take(n)  # tpyc: warning(/copies Node into owned storage/)
    print("own: take", s.got, n.v)
    # the same copy, whatever lvalue overload the C++ side also declares
    s.keep(n)  # tpyc: warning(/copies Node into owned storage/)
    n.v += 1
    print("own: keep", s.got, n.v)
    i = 3
    s.take_i(i)  # tpyc: ok
    print("own: int", s.got, i)
    t = "abcd"
    s.take_s(t)  # tpyc: ok
    print("own: str", s.got, t)
