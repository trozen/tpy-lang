# error_marker_mro_upcast_nonsend with the non-Send `A` defined after `Sub`: refused alike
# (BUGS.md#substituted-marker-nonsend-silent-keep).
from tpy import int32, Ptr, Send


class Base[T]:
    def get(self) -> int32:
        return 1


class Mid[U](Base[Send[U]]):
    pass


class Sub(Mid["A"]):
    pass


class A:
    p: Ptr[int32]
    n: int32


def take(b: Base[A]) -> int32:
    return b.get()


def main() -> None:
    print(take(Sub()))  # tpyc: error(/Type mismatch in argument 'b': expected Base\[A\], got Sub/)


main()
