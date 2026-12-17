# The records and the generic helper the sections share.
from tpy import int32


class Box:
    xs: list[int32]

    def __init__(self, n: int32) -> None:
        self.n = n
        self.xs = [n]

    def __iadd__(self, o: "Box") -> "Box":
        self.n += o.n
        return self

    def __enter__(self) -> "Box":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


class BoxErr(Exception):
    xs: list[int32]

    def __init__(self, n: int32) -> None:
        super().__init__()
        self.xs = [n]


class H:
    b: Box
    c: Box

    def __init__(self) -> None:
        self.b = Box(1)
        self.c = Box(2)

    def get_b(self) -> Box:
        return self.b

    def get_c(self) -> Box:
        return self.c

    # method: a borrow-tuple local's element, rebound to a parameter
    def rebind(self, q: Box) -> None:
        t = (self.b, 1)
        a = t[0]  # tpyc: ok
        a.n = 11
        a = q  # tpyc: ok
        a.n = 12
        print("method", self.b.n, q.n)


def first[T](xs: list[T]) -> T:
    return xs[0]
