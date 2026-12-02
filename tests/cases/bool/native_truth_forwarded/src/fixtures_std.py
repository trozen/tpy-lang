# Bindings named through std, a template-id, a typedef, one C++ type bound
# twice, a class nested in another, and a C++ class with its own truth.
__tpy__ = {"includes": ["native_types.hpp", "<string>"]}
from tpy import Own, Ptr
from tpy.extern import native


@native("std::string")
class Text:
    # the truth is the string's emptiness, inverted, so the stub's
    # operation is told apart from the C++ type's own
    @native("empty")
    def __bool__(self) -> bool: ...


@native("tmpl::Box<int>")
class IntBox:
    has: bool

    @native("full")
    def __bool__(self) -> bool: ...


@native("FlagAlias")
class Aliased:
    on: bool

    @native("live")
    def __bool__(self) -> bool: ...


@native("Dual")
class DualOn:
    on: bool

    @native("is_on")
    def __bool__(self) -> bool: ...


@native("Dual")
class DualOff:
    on: bool

    @native("is_off")
    def __bool__(self) -> bool: ...


@native("n::Outer::Inner")
class Inner:
    # never truth-tested: binding a nested class builds
    b: bool


@native("mixed::Mixed")
class Mixed:
    on: bool

    @native("is_on")
    def __bool__(self) -> bool: ...


@native("word")
def word() -> Own[Text]: ...


@native("mixed::Mixed")
class MixedPlain:
    # a second binding of the same C++ type, with no truth dunder
    on: bool


@native("IntVec")
class IntVec:
    # no truth dunder over an empty std::vector alias
    pass


@native
class Lit:
    # no truth dunder over a class with its own false operator bool
    pass


@native
class Opaque2:
    pass


@native("HandleT")
class HandleT:
    pass


@native("mk_handle")
def mk_handle() -> Ptr[Opaque2]: ...


@native("mk_typedef")
def mk_typedef() -> Ptr[HandleT]: ...
