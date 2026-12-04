# A cross-module plain-union alias renamed on import (`Shape as MyShape`)
# names the defining module's union at a local declaration and a parameter;
# the local's storage slot spells the alias by its defining module.
from shapes import Circle, Rect, Shape as MyShape


def describe(s: MyShape) -> str:
    if isinstance(s, Circle):
        return "circle"
    assert isinstance(s, Rect)
    return "rect"


def grow(s: MyShape) -> None:
    if isinstance(s, Circle):
        s.radius += 1


def main() -> None:
    circle = Circle(10)
    c: MyShape = circle  # tpyc: ok
    grow(c)  # the parameter aliases `circle`: the write is seen through it
    print(describe(c), circle.radius)
    d: MyShape = Rect(3)  # a fresh value in the renamed alias's slot
    print(describe(d))

main()
