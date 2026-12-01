# error_inherited_variant_name_member with the base defined after its
# subclass: the base's variants are named first, so the subclass member that
# takes a variant's C++ name is refused as when the base comes first (not
# called in place of the variant).
from typing import overload

from tpy import int32


class Sub(Base):
    def f__int32(self, x: int32) -> int32:  # tpyc: error(/'Sub.f__int32' has the same name the compiler gives the inherited variant 'Base.f\(x: int32\)'/)
        return 999


class Base:
    @overload
    def f(self, x: int32) -> int32: ...
    @overload
    def f(self, x: str) -> int32: ...
    def f(self, x: int32 | str) -> int32:
        if isinstance(x, str):
            return 0
        return x


def main() -> None:
    print(Sub().f(5))


main()
