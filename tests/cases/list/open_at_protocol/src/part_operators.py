# An operator picks its version at the type the number has so far and leaves the
# number open, also where its versions take different number types.
from tpy import Own, dispatch, int32, int64


class Offset:
    base: int64

    def __init__(self, base: int64) -> None:
        self.base = base

    @dispatch
    def __add__(self, o: int32) -> int32:
        return 32

    @dispatch
    def __add__(self, o: float) -> int32:
        return 1

    @dispatch
    def __mul__(self, o: int64) -> int32:
        return 64

    @dispatch
    def __mul__(self, o: int) -> int32:
        return 0


# at `Tagged[str]` one version takes a number, whatever the class declares
class Tagged[T]:
    tag: T

    def __init__(self, tag: Own[T]) -> None:
        self.tag = tag

    @dispatch
    def __add__(self, o: int64) -> int64:
        return o

    @dispatch
    def __add__(self, o: T) -> int64:
        return 7

    @dispatch
    def __radd__(self, o: int64) -> int64:
        return o

    @dispatch
    def __radd__(self, o: T) -> int64:
        return 7


def main() -> None:
    f = Offset(1)
    i = 1  # tpyc: type(int)
    print("operator", f + i)  # tpyc: ok
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("operator", i)
    j = 1  # tpyc: type(int)
    print("operator", f * j)  # tpyc: ok
    j = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("operator", j)
    t = Tagged("a")
    k = 1  # tpyc: type(int)
    print("generic", t + k, k + t)  # tpyc: ok
    k = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("generic", t + k, k + t)
