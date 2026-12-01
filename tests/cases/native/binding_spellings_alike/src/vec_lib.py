# The native record `part_static` reaches module-qualified.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import Own, int32
from tpy.extern import native, cpp_template


@native
class Vec2:
    x: int32
    y: int32

    @staticmethod
    def zero() -> Own[Vec2]: ...

    @native
    @staticmethod
    def zero_bare() -> Own[Vec2]: ...

    @native("zero")
    @staticmethod
    def zero_named() -> Own[Vec2]: ...

    @native("zero_free", function=True)
    @staticmethod
    def zero_fn() -> Own[Vec2]: ...

    @cpp_template("::Vec2::zero()")
    @staticmethod
    def zero_tmpl() -> Own[Vec2]: ...


# An unnamed free-function static and member: their own declared names.
@native
class Ops:
    def __init__(self) -> None: ...

    @staticmethod
    @native(function=True)
    def take_plain(x: int32) -> int32: ...

    @native(function=True)
    def ops_has(self, x: int32) -> bool: ...


# Generic statics: a free-function binding is its free function, a member
# binding `GOps::twice` (C++ deduces), a template its expansion.
@native
class GOps:
    @staticmethod
    @native("twice_free", function=True)
    def twice_fn[T](x: T) -> T: ...

    @staticmethod
    def twice[T](x: T) -> T: ...

    @staticmethod
    @cpp_template("::twice_free({0})")
    def twice_tmpl[T](x: T) -> T: ...
