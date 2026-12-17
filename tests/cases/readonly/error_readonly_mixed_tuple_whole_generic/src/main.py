# A mixed tuple parameter (a readonly leaf beside an owned one) passed whole to
# a generic `Own[T]` does not lower (BUGS.md#nocopy-tuple-whole-literal-generic-rejects).
from tpy import Own, int32, readonly

class A:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def ident[T](x: Own[T]) -> Own[T]:
    return x


def f(t: tuple[Own[readonly[A]], Own[A]]) -> int32:
    u = ident(t)  # tpyc: error(/call\.generic_arg_shape/)
    return u[1].v


print(f((A(1), A(2))))
