# A generic function's integer type parameter is not inferred from the
# enclosing class's own integer parameter: the call is refused in sema
# rather than reaching the C++ build (TODO.md "Integer type parameters of a
# generic function").
from tpy import int32, Array


def total[M: int](a: Array[int32, M]) -> int:
    return len(a)


class Buf[N: int]:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def fill(self, a: Array[int32, N]) -> int:
        return total(a)  # tpyc: error(/Cannot infer type arguments for 'total'/)


def main() -> None:
    a = Array[int32, 3]()
    print(Buf[3]().fill(a))


main()
