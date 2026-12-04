# A subclass ClassVar shadowing a deduced one keeps its type: a float
# shadow of the base's int32 is refused.
# Restriction: LANGUAGE_FEATURES.md "Class-Level Final and ClassVar" (same-type shadow).
from typing import ClassVar


class Base:
    N: ClassVar = 10


class Sub(Base):
    N: ClassVar = 1.5  # tpyc: error(/shadows base 'Base.N' with incompatible type 'float' \(expected 'int32'\)/)


print(Sub.N)
