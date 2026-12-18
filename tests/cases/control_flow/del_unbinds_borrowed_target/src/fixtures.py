# Types shared by the del_unbinds_borrowed_target sections.
class Box:
    def __init__(self, v: int) -> None:
        self.v = v


class Drop:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        print("drop", self.v)


def first[T](xs: list[T]) -> T:
    return xs[0]


def first_box(xs: list[Box]) -> Box:
    return xs[0]
