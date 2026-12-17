# own_iter() takes its operand over; a fresh readonly result is not given
# up either (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, own_iter, readonly


class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def mk() -> Own[readonly[list[A]]]:
    return [A(1)]


def f() -> None:
    for x in own_iter(mk()):  # tpyc: error(/own_iter\(\) takes ownership of its argument, which holds a readonly object it never gives up/)
        print(x.v)


f()
