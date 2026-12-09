# Two dataclass subclasses inherit one parent default: each constructor holds
# its own. A factory default is a fresh value from the factory at every slot,
# an optional field's too.
from dataclasses import dataclass, field
from tpy import int32


@dataclass
class Parent:
    x: int32 = 5
    o: int32 | None = 6


@dataclass
class Child1(Parent):
    a: int32 = 1


@dataclass
class Child2(Parent):
    b: int32 = 2


@dataclass
class Fact:
    # The factory's '' at the field, the constructor and a keyword fill.
    v: str | None = field(default_factory=str)  # tpyc: ok
    y: int32 = 0


def main() -> None:
    c1 = Child1()
    c2 = Child2()
    print("siblings", c1.x, c1.o, c1.a, c2.x, c2.o, c2.b,
          "twin", Child1(5, 6).x, Child2(5, 6).o)
    f = Fact()
    g = Fact(y=1)
    print("factory", f.v is None, f.v == "", g.v is None, g.v == "",
          "twin", Fact(str()).v == "")
