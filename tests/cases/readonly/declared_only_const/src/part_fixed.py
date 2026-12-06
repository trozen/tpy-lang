# Shapes that failed while an undeclared receiver or element was inferred
# const: each now builds and prints what CPython prints.
from tpy import int32, readonly


class Adder:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @readonly
    def __call__(self, x: int32) -> int32:
        return self.k + x


class B:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def bump(self) -> int:
        self.n += 1
        return self.n


def call_readonly(a: readonly[Adder]) -> int32:
    # A readonly callable object runs its `@readonly __call__`.
    return a(1)  # tpyc: ok


def capture_loop_var(xs: list[B]) -> None:
    for x in xs:
        match x:
            # A capture of the loop variable over a mutable list.
            case c:
                c.bump()  # tpyc: ok


def filter_writes(xs: list[B]) -> int:
    count = 0
    # The predicate writes the elements it is handed.
    for v in filter(lambda v: v.bump() > 0, xs):  # tpyc: ok
        count += v.n
    return count


def main() -> None:
    print("fixed call", call_readonly(Adder()))
    xs = [B(1), B(2)]
    capture_loop_var(xs)
    print("fixed capture", xs[0].n, xs[1].n)
    print("fixed filter", filter_writes(xs), xs[0].n)
