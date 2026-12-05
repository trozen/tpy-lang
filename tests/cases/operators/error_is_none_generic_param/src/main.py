# `x is None` on an operand of an unbounded type parameter is refused: it
# is None at some instantiations and never at others, so the type says it
# with `T | None` (BUGS.md#identity-generic-param-rejects); CPython answers
# per argument.
class A:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def is_none[T](x: T) -> bool:
    return x is None  # tpyc: error(/'x' is a 'T', which may be None at some instantiations.*spell its type 'T \| None'/)


o: A | None = None
print(is_none(o), is_none(A(1)))
