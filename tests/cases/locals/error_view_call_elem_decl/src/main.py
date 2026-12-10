# An element read off a view a slice hands back is refused as a declaration
# source (BUGS.md#view-call-elem-decl-refused); CPython binds the element.
from tpy import int32


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def via_tail(xs: list[A]) -> None:
    # The subject: the slice's view is no durable root for the element.
    a = xs[1:][0]  # tpyc: error(/decl\.borrow_source/)
    a.n += 100
    print("tail", xs[1].n, a.n)


def main() -> None:
    via_tail([A(1), A(2)])


main()
