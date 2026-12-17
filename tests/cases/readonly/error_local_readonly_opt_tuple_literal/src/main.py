# A tuple literal holding a reference bound to an Optional tuple local declared
# readonly is refused (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(a: A) -> None:
    t: readonly[tuple[A, int32]] | None = (a, 1)  # tpyc: error(/A tuple literal cannot bind 't' declared .* yet: .*drop the annotation, or bind the tuple to a name first when its reference elements are records/)
    if t is not None:
        print(t[0].n)


f(A(1))
