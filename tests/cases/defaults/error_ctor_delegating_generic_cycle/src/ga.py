from tpy import ValueType, int64
import gb


class Seed(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        self.n = n


class Box[T](ValueType):
    v: int64

    def __init__(self, v: Seed = Seed(3)) -> None:  # tpyc: error(/generic class 'Box' is not supported yet in this form in a module of an import cycle/)
        self.v = v.n


def make() -> Box[int64]:
    return Box[int64]()


def twice(n: int64) -> int64:
    return n * 2
