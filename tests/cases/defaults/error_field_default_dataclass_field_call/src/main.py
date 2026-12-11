# A dataclass field's default written as `field(default=...)` is a constant
# as the plain one is: a call there is refused with the dataclass's remedy,
# a documented restriction (docs/LANGUAGE_FEATURES.md "Default parameter and
# field values": a field's default is a constant).
from dataclasses import dataclass, field
from tpy import int32


def seed() -> int32:
    return 4


@dataclass
class Box:
    n: int32 = field(default=seed())  # tpyc: error(/Default field value must be a constant expression .*; use field\(default_factory=...\)/)


def main() -> None:
    print(Box().n)


main()
