# `Own[T]` at an explicit `T = readonly[N]` owns an `N`, as the twin's
# `Own[readonly[N]]` does: a `@nocopy` payload moves in and out, never copied.
from tpy import readonly, Own, nocopy


@nocopy
class N:
    def __init__(self, s: str) -> None:
        self.s = s

    @readonly
    def clone(self) -> Own['N']:
        return N(self.s)


def consume[T](x: Own[T]) -> Own[T]:
    return x


def store[T](x: Own[T]) -> Own[list[T]]:
    xs: list[T] = []
    xs.append(x)  # tpyc: ok
    return xs


def ro(n: readonly[N]) -> None:
    print("own ro consume", consume[readonly[N]](n.clone()).s)  # tpyc: ok
    print("own ro store", store[readonly[N]](n.clone())[0].s)  # tpyc: ok


def main() -> None:
    ro(N("ORIGINAL"))
