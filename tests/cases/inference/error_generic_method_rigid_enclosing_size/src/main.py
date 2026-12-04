# An `Array[int32, M]` argument binds nothing at the enclosing class's `N`,
# so the call is refused; a literal length for `N` is refused the same way.
from tpy import int32, Array


class A[N: int, M: int]:
    def apply[V](self, xs: Array[int32, N], v: V) -> V:
        xs[0] = 9
        return v

    def outer(self, xs: Array[int32, M]) -> int32:
        return self.apply(xs, 7)  # tpyc: error(/Cannot infer type arguments for method 'apply'/)


def main() -> None:
    a = Array[int32, 4]()
    print(A[3, 4]().outer(a), a[0])


main()
