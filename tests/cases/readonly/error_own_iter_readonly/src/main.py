# own_iter() takes its operand over; a holder of a readonly object never
# gives it up (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import int32, nocopy, own_iter, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f() -> None:
    xs: readonly[list[N]] = [N(1)]
    for x in own_iter(xs):  # tpyc: error(/own_iter\(\) takes ownership of .xs., which holds a readonly object it never gives up/)
        print(x.n)


f()
