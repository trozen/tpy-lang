# A generic returning a generic call's open `tuple[T, int32]` result over its
# own `Own[T]` parameter would hand back a pointer into that parameter; the
# body is refused once for every `T`, as its concrete twin is.
from tpy import Own, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def tag[T](r: T) -> tuple[T, int32]:
    return (r, 1)


def relay[T](x: Own[T]) -> tuple[T, int32]:
    # The subject: the result points into `x`, destroyed at return.
    return tag(x)  # tpyc: error(/Cannot return this tuple: its non-value elements are returned by reference into storage owned by the function/)


def main() -> None:
    r, k = relay(Rec(5))
    print(r.n, k)


main()
