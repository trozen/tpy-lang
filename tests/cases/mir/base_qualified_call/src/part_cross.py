# Base-qualified calls on a base from another module: the qualifier spells the base's
# module-qualified C++ name (`this->::tpyapp::shapes::Shape::area()`).
from shapes import Cell, Shape


class Square(Shape):  # tpyc: warning(/Method 'Square.area' hides 'Shape.area'/)  # expected static-dispatch warning
    # cross-module base
    def area(self) -> int:  # tpyc: mir(covered)
        return super().area() + Shape.area(self)

    def both(self) -> int:  # tpyc: mir(covered)
        return super().scaled(2) + Shape.scaled(self, 3)


class Tagged[T](Cell[T]):  # tpyc: warning(/Method 'Tagged.get' hides 'Cell.get'/)  # expected static-dispatch warning
    def __init__(self, v: T, alt: T) -> None:
        super().__init__(v)
        # storing a type parameter may copy, which TPy shows
        self.alt = alt  # tpyc: warning(/may copy T into field/)

    # the override answers its own field, so a base call that reached it would print `alt`
    def get(self) -> T:
        return self.alt

    # cross-module generic base
    def super_get(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return super().get()

    def base_get(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return Cell.get(self)


def main() -> None:
    s = Square(2)
    print("cross:", s.area(), s.both())
    t = Tagged("x", "y")
    print("cross generic:", t.get(), t.super_get(), t.base_get())
