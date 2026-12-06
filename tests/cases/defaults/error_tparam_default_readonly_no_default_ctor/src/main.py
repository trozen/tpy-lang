# A filled `T()` default whose `T` is `readonly[NoDef]` is checked against the
# class's constructor, as the `NoDef` binding is: no silent default object.
from tpy import int32, readonly


class NoDef:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def second[T](a: T, b: T = T()) -> T:
    return b


def from_readonly(c: readonly[NoDef]) -> int32:
    return second(c).v  # tpyc: error(/'NoDef\(\)' expects 1 argument\(s\), got 0/)


def main() -> None:
    print(from_readonly(NoDef(3)))


main()
