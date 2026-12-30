# Generic, nested, enum and protocol twins of two private modules.
from pkg import _a
from pkg._a import Bag, Color, Named, Outer, Shape, Source
from pkg._b import Bag as BagB, Color as ColorB, Named as NamedB, Outer as OuterB
from pkg._b import Source as SourceB
from tpy import Own, int32


class NamesA:
    def name_a(self) -> str:
        return "name a"

    def item_a(self) -> int32:
        return 12


class NamesB:
    def name_b(self) -> str:
        return "name b"

    def item_b(self) -> int32:
        return 34


# A static protocol in its two forms: a parameter's type and a bound.
def call_a(n: Named) -> str:
    return n.name_a()


def call_b(n: NamedB) -> str:
    return n.name_b()


def bound_a[T: Named](n: T) -> str:
    return n.name_a()


def bound_b[T: NamedB](n: T) -> str:
    return n.name_b()


def item_a(x: Source[int32]) -> int32:
    return x.item_a()


def item_b[T: SourceB[int32]](x: T) -> int32:
    return x.item_b()


class HeldB[T: NamedB]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item

    def name(self) -> str:
        return self.item.name_b()


class Square(Shape):
    asked: int32

    def __init__(self) -> None:
        self.asked = 0

    def area(self) -> int32:
        self.asked += 1
        return 9


def area(s: Shape) -> int32:
    return s.area()


def color_a(c: Color) -> str:
    return "red" if c == Color.RED else "not red"


def color_b(c: ColorB) -> str:
    return "green" if c == ColorB.GREEN else "not green"


def main() -> None:
    bag_a = Bag(["x"])
    bag_b = BagB(["y"])
    bag_a.item.append("more")
    print("generic", bag_a.tag(), bag_b.tag(), bag_a.item, bag_b.item)
    in_a = Outer.Inner()
    in_b = OuterB.Inner()
    in_a.log.append("more")
    print("nested", in_a.log, in_b.log)
    print("enum", Color.RED.value, ColorB.RED.value, Color.BLUE.name, ColorB.GREEN.name)
    print("enum parameter", color_a(Color(1)), color_b(ColorB(8)), color_b(ColorB.RED))
    print("protocol", call_a(NamesA()), call_b(NamesB()), bound_a(NamesA()), bound_b(NamesB()))
    print("protocol bound", HeldB(NamesB()).name())
    print("protocol type argument", item_a(NamesA()), item_b(NamesB()))
    square = Square()
    print("dynamic a", area(square), square.asked)
    print("macro", _a.Marked().mark())
