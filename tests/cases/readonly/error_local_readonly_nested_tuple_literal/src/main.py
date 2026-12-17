# A nested tuple literal holding a reference, bound to a tuple local declared
# readonly, is refused (BUGS.md#readonly-tuple-literal-local-copies).
from tpy import int32, readonly


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def f(a: A) -> None:
    t: readonly[tuple[tuple[A, int32], int32]] = ((a, 1), 2)  # tpyc: error(/A tuple literal cannot bind 't' declared .*per element \('tuple\[readonly\[tuple\[A, int32\]\], int32\]'\)/)
    print(t[0][0].n)


f(A(1))
