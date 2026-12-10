from tpy import int32  # tpyc: error(/cannot copy non-copyable type 'Pinned' into owned storage/)
# Two generics get the same macro fragment, so their copy warnings are
# identical; the instantiation at a non-copyable type promotes the second
# one to an error. The error is located at the fragment's own line number
# (BUGS.md#macro-fragment-diag-local-line).
from addsink import sink


@sink
def first[T](v: T) -> int32:
    xs: list[T] = []
    return len(xs)


@sink
def second[T](v: T) -> int32:
    xs: list[T] = []
    return len(xs)


class Pinned:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        self.n = 0


def main() -> None:
    print(first(1))
    # The subject: `second`'s copy of `v` into `xs` at `Pinned`.
    print(second(Pinned(1)))


main()
