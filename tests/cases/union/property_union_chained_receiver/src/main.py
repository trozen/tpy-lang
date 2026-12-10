# A union-returning property through a chained receiver binds a union local
# aliasing the shape.
from tpy import int32


class Circle:
    radius: int32

    def __init__(self, radius: int32) -> None:
        self.radius = radius


class Square:
    side: int32

    def __init__(self, side: int32) -> None:
        self.side = side


class Canvas:
    _shape: Circle | Square

    def __init__(self, s: Circle | Square) -> None:
        # A field stores its value: the union argument is copied in, where
        # CPython shares it -- the visible difference the warning names.
        self._shape = s  # tpyc: warning(/copies Circle \| Square into field/)

    @property
    def shape(self) -> Circle | Square:
        return self._shape


class Holder:
    canvas: Canvas

    def __init__(self, c: Canvas) -> None:
        # The same for the Canvas argument stored into the field.
        self.canvas = c  # tpyc: warning(/copies Canvas into field/)


def show(h: Holder) -> None:
    s = h.canvas.shape  # tpyc: ok
    print(isinstance(s, Circle))
    # Mutate after binding: the write lands in the holder's shape.
    if isinstance(s, Circle):
        s.radius += 10
    shape = h.canvas.shape
    if isinstance(shape, Circle):
        print(shape.radius)


def main() -> None:
    show(Holder(Canvas(Circle(1))))


main()
