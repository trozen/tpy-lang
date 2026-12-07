# A constant generic `N` read in a constructor body reads as in a method:
# member init, body statements, closures, comprehensions, base-init args.
from tpy import Fn, int32, int64


def call(f: Fn[[], int32]) -> int32:
    return f()


class Base:
    def __init__(self, n: int32) -> None:
        self.n = n


class Fixed[N: int](Base):
    cap: int32
    wide: int64
    total: int32
    gen_sum: int32

    def __init__(self) -> None:
        # The base initializer's argument.
        super().__init__(N)  # tpyc: ok
        # A member init.
        self.cap = N  # tpyc: ok
        # A wider field converts from `N` itself.
        self.wide = N  # tpyc: ok
        # A local declaration and an augmented assign.
        x: int32 = N  # tpyc: ok
        x += N  # tpyc: ok
        self.total = x
        # An augmented field assign.
        self.cap += N  # tpyc: ok
        print("ctor print", N)  # tpyc: ok

        # A nested def, a lambda and a bound comprehension.
        def inner() -> int32:
            return N + 1  # tpyc: ok

        doubled = [N for _ in range(2)]  # tpyc: ok
        print("ctor closures", inner(), call(lambda: N * 2), doubled)  # tpyc: ok
        # A genexpr written in the constructor.
        self.gen_sum = sum(N for _ in range(2))  # tpyc: ok


class Grid[N: int]:
    size: int32

    def __init__(self) -> None:
        # The base's own constructor read, through the subclass's binding.
        self.size = N * N  # tpyc: ok


class Square[M: int](Grid[M]):
    side: int32

    def __init__(self) -> None:
        super().__init__()
        # A subclass reads its own parameter, bound to the base's.
        self.side = M  # tpyc: ok


def main() -> None:
    fx = Fixed[3]()
    print("ctor fields", fx.n, fx.cap, fx.wide, fx.total, fx.gen_sum)
    sq = Square[4]()
    print("ctor inherited", sq.size, sq.side)
