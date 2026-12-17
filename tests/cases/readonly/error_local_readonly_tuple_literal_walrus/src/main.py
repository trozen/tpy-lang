# A walrus rebinding a tuple local declared readonly from a tuple literal is
# refused as the declaration is (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(a: A, rt: readonly[tuple[A, int32]], c: bool) -> None:
    t: readonly[tuple[A, int32]] = rt
    if c and (t := (a, 1))[1] == 1:  # tpyc: error(/A tuple literal cannot bind 't' declared 'readonly\[tuple\[A, int32\]\]' yet/)
        pass
    print(t[0].n, t[1])


a = A(1)
f(a, (a, 2), True)
