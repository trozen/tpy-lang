# A `default_factory` class inheriting an initializer that takes a
# default computed at each call is refused at the field.
from dataclasses import dataclass, field
from tpy import ValueType, int32


class Seed(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Base(ValueType):
    n: int32

    def __init__(self, x: Seed = Seed(7)) -> None:
        self.n = x.v


class Child(Base):
    pass


@dataclass
class Holds:
    b: Child = field(default_factory=Child)  # tpyc: error(/Field 'b' has default_factory 'Child', whose initializer takes a default computed at each call; use a constant default or compute it in '__init__'/)

    def __eq__(self, other: 'Holds') -> bool:
        return self.b.n == other.b.n


def main() -> None:
    print(Holds().b.n)


main()
