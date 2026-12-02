# The bindings every part tests: each truth dunder bound to a C++ operation
# of another name, or spelled another way.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32, Own
from tpy.extern import native, cpp_template


@native
class Bag:
    @native("size")
    def __len__(self) -> int32: ...

    @native("add")
    def add(self, x: int32) -> None: ...


@native
class Flag:
    on: bool

    @native("is_on")
    def __bool__(self) -> bool: ...


@native
class Lamp:
    lit: bool

    @cpp_template("{self}.lit")
    def __bool__(self) -> bool: ...


@native
class Crate:
    n: int32

    @native("crate_count", function=True)
    def __len__(self) -> int32: ...


@native("shop::Shelf")
class Shelf:
    n: int32

    @native("count")
    def __len__(self) -> int32: ...


@native
class Dflt:
    n: int32

    @native("count")
    def __len__(self, extra: int32 = -2) -> int32: ...


@native
class CHandle:
    fd: int32

    @native("is_open")
    def __bool__(self) -> bool: ...


class SubBag(Bag):
    pass


def full_bag() -> Own[Bag]:
    b = Bag()
    b.add(1)
    return b


@native("HostRoot")
class Root:
    def __bool__(self) -> bool: ...

    def flag(self) -> bool: ...
