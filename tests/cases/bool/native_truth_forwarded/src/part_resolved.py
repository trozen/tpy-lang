# The truth test runs the call the explicit `x.__bool__()` / `x.__len__()`
# resolves to: its TPy defaults (a Final constant), its declared result
# type, the definer's binding at the class's type arguments, through an
# inherited generic base too. The binding's C++ member is named
# unqualified, so a subclass's own member of the bound name answers
# (TODO.md "Call an inherited binding through its declaring base").
from typing import Any, Final
from tpy import Own, int32, readonly
from tpy.extern import native, cpp_template
from fixtures import Flag

N: Final[int32] = 2


@native
class Pick:
    val: int32

    @native("test")
    def __bool__(self, n: int32 = N) -> bool: ...


@native
class Ratio:
    val: int32

    @native("test")
    def __len__(self) -> float: ...  # tpyc: warning(/CPython raises TypeError/)


class Shadow(Flag):
    # its own `is_on`, the C++ name `Flag.__bool__` is bound to; declared
    # readonly so a box's const truth test can call it
    @readonly
    def is_on(self) -> bool:
        return True


@native("std::vector")
class Vec[T]:
    @cpp_template("sizeof({T}) == 4 && {self}.empty()")
    def __bool__(self) -> bool: ...


class IntVecChild(Vec[int32]):
    pass


@native
class Cell[T]:
    @native("held")
    def __bool__(self) -> bool: ...

    @native("count")
    def __len__(self) -> int32: ...


class CellChild[U](Cell[U]):
    pass


@native
class LitTrue:
    on: bool


class LenOver(LitTrue):
    # a TPy __len__ over a binding whose C++ type is true
    def __init__(self) -> None:
        self.on = False

    def __len__(self) -> int32:
        return 0


@native
class Idx:
    val: int32

    @native("to_index")
    def __index__(self) -> int32: ...


class Counted:
    def __len__(self) -> Own[Idx]:
        return Idx(0)


@native
class Host:
    n: int32

    @native("on")
    def __bool__(self) -> bool: ...


@native("std::string")
class SBind:
    @native("empty")
    def __bool__(self) -> bool: ...


@native
class IdxHost:
    n: int32


@native("tpy::builtin_any")
def native_any(xs: readonly[list[int32]]) -> bool: ...


def off_shadow() -> Own[Shadow]:
    s = Shadow()
    s.on = False
    return s


def main() -> None:
    ps = [Pick(0)]
    p = ps[0]
    # a Final default the call fills: test(2) of 0; any() answers by the
    # C++ type, True where CPython says False -- a pinned known divergence,
    # BUGS.md#native-truth-erased-in-generics
    print("final default:", p.__bool__(), bool(p), any(ps))  # tpyc: ok
    r = Ratio(1)
    try:
        t = bool(r)  # tpyc: ok
        print("float __len__:", t)
    except TypeError:
        print("float __len__: TypeError")
    ss = [Shadow(), Shadow()]
    for x in ss:
        x.on = False
    s = ss[0]
    # Shadow.is_on answers for the bound Flag.__bool__, where Python's rule
    # calls Flag's (BUGS.md#inherited-binding-subclass-member-answers);
    # any() by the C++ type
    # (BUGS.md#native-truth-erased-in-generics)
    print("shadowed binding:", s.is_on(), bool(s), not s, any(ss))  # tpyc: ok
    # the explicit call of the inherited binding: Shadow.is_on too
    print("shadowed explicit:", s.__bool__(), off_shadow().__bool__())  # tpyc: ok
    cc = CellChild[int32]()
    # an inherited generic binding at the subclass's type argument
    print("generic subclass explicit:", cc.__bool__(), cc.__len__())  # tpyc: ok
    v = Vec[int32]()
    c = IntVecChild()
    # {T} at the class's arguments, and at an inherited base's
    print("generic binding:", bool(v), bool(c), 1 if c else 0)  # tpyc: ok
    o = LenOver()
    # LenOver.__len__, not the C++ operator bool of its base
    print("TPy __len__ over a binding:", bool(o), 1 if o else 0, not o)  # tpyc: ok
    k = Counted()
    # the result's bound __index__ (to_index)
    print("bound __index__ of a __len__ result:", bool(k))  # tpyc: ok
    a: Any = Host(0)
    # only the stub's operation is built into the Any's truth
    print("Any of a binding:", 1 if a else 0)  # tpyc: ok
    # the host's unrelated C++ __index__ is never instantiated by the box
    ia: Any = IdxHost(1)  # tpyc: ok
    print("Any of a host with an unrelated __index__:", 1 if ia else 0)
    # a std::string binding declaring __bool__ is tested by its stub's call;
    # a `Truthy | None` parameter's C++ concept cannot see that call (an
    # approved build break): BUGS.md#native-renamed-method-invisible-to-concept
    sb = SBind()
    print("std::string binding:", bool(sb))  # tpyc: ok
    print("one-argument builtin_any:", native_any([1, 0]))  # tpyc: ok
    u: Shadow | int32 = off_shadow()
    w: Any = off_shadow()
    # the inherited op through a union, an Any: Shadow.is_on answers, as
    # above; all / any by the C++ type, True True where CPython says
    # False False (BUGS.md#native-truth-erased-in-generics)
    print("inherited op:", bool(u), 1 if w else 0, all(ss), any(ss))  # tpyc: ok
