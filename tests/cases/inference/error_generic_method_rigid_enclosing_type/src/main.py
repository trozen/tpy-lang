# A generic method's parameter spelled in the enclosing class's `T` takes
# only `T`: a `list[U]` argument binds nothing, so the call is refused.
from tpy import int32


class A[T, U]:
    def apply[V](self, xs: list[T], v: V) -> V:
        return v

    def outer(self, xs: list[U]) -> int32:
        return self.apply(xs, 7)  # tpyc: error(/Cannot infer type arguments for method 'apply'/)


def main() -> None:
    print(A[int32, str]().outer(["hi"]))


main()
