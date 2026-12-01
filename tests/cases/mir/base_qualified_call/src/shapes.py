# The bases part_cross subclasses from another module.


class Shape:
    def __init__(self, w: int) -> None:
        self.w = w

    def area(self) -> int:
        return self.w * self.w

    def scaled(self, k: int) -> int:
        return self.w * k


class Cell[T]:
    def __init__(self, v: T) -> None:
        # storing a type parameter may copy, which TPy shows
        self.v = v  # tpyc: warning(/may copy T into field/)

    def get(self) -> T:
        return self.v
