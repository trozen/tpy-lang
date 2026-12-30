# `cpp_return_type=` on a method of a generic class may name the class's type
# parameter, or an alias: the call is cast to the declared return type.
from tpy import int32, uint64
from tpy.extern import native

type Wide = uint64


@native("std::vector")
class Vec[T]:
    @native("push_back")
    def add(self, value: T) -> None: ...

    # the type parameter of the class
    @native("front", cpp_return_type=T)
    def first(self) -> int32: ...

    # an alias
    @native("size", cpp_return_type=Wide)
    def count(self) -> int32: ...


def main() -> None:
    v: Vec[uint64] = Vec[uint64]()
    v.add(7)
    print("parameter", v.first())  # tpyc: ok
    print("alias", v.count())  # tpyc: ok


main()
