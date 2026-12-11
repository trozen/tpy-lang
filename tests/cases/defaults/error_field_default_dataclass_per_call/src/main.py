# A dataclass field's default is a constant: CPython evaluates it once, as
# the class is created, so a value built at each construction is refused
# with the dataclass's own remedy, `field(default_factory=...)`.
from dataclasses import dataclass
from tpy import ValueType, int64


@dataclass
class Point(ValueType):
    x: int64 = 0
    y: int64 = 0


@dataclass
class Shape:
    origin: Point = Point(1, 2)  # tpyc: error(/Default field value must be a constant expression .*; use field\(default_factory=...\)/)


def main() -> None:
    print(Shape().origin.x)


main()
