from tpy import Ptr, int32

class Point:
    x: int32
    y: int32
    def __init__(self, x: int32, y: int32) -> None:
        self.x = x
        self.y = y
    def sum(self) -> int32:
        return self.x + self.y

def use_fields(p: Ptr[Point]) -> None:
    # Multiple field accesses on same pointer in one expression
    print(p.x + p.y)  # tpyc: nullable(p)

def use_methods(p: Ptr[Point]) -> None:
    # Method + field access on same pointer: the call runs first and proves it
    print(p.sum(), p.x)  # tpyc: non_null(p)

def test() -> None:
    pt: Point = Point(3, 7)
    p: Ptr[Point] = pt
    use_fields(p)
    use_methods(p)

test()
