# A readonly right operand is not converted through its `__int__`: a mutating
# one would write the object.
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly(False)
    def __int__(self) -> int32:
        self.n += 1
        return self.n


def f(a: readonly[A], k: int32) -> None:
    print(k + a)  # tpyc: error(/Invalid operand types for '\+': int32 and readonly\[A\]/)


f(A(1), 2)
