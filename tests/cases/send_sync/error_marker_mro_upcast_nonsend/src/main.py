# `Sub(Mid[A])`, `Mid[U](Base[Send[U]])`, non-Send `A`: not a `Base[A]` (LANGUAGE_FEATURES.md
# "Thread Safety Markers (Send/Sync)"); BUGS.md#substituted-marker-nonsend-silent-keep.
from tpy import int32, Ptr, Send


class Base[T]:
    def get(self) -> int32:
        return 1


class Mid[U](Base[Send[U]]):
    pass


class A:
    p: Ptr[int32]
    n: int32


class Sub(Mid[A]):
    pass


def take(b: Base[A]) -> int32:
    return b.get()


def main() -> None:
    print(take(Sub()))  # tpyc: error(/Type mismatch in argument 'b': expected Base\[A\], got Sub/)


main()
