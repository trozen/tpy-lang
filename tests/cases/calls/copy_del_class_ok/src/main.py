# copy() stays accepted for a `__del__` class with `__copy__`, and for a Span
# over `__del__` elements (the copy is another view of the same elements).
from tpy import Own, Span, copy


class Counted:
    def __init__(self, v: int) -> None:
        self.v = v

    def __copy__(self) -> Own["Counted"]:
        return Counted(self.v)

    def __del__(self) -> None:
        pass


class Pinned:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        pass


def with_copy() -> None:
    p = Counted(1)
    # the class's own __copy__ makes it copyable: the copy is independent
    q = copy(p)  # tpyc: ok
    q.v = 2
    print("with_copy:", p.v, q.v)


def span_copy() -> None:
    xs = [Pinned(1), Pinned(2)]
    sp = Span[Pinned](xs)
    # copying the view copies no element: a write through it reaches xs
    sp2 = copy(sp)  # tpyc: ok
    sp2[0].v = 10
    print("span_copy:", xs[0].v, xs[1].v)


def main() -> None:
    with_copy()
    span_copy()


main()
