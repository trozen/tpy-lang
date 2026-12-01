# Bases `Mid[A]` (over `Base[Send[U]]`) and `Base[A]`, Send `A` defined after them: both
# define `get`, so `Sub` must override (LANGUAGE_FEATURES.md "Multiple Inheritance (D22)").
from tpy import Send, int32


class Base[T]:
    def get(self) -> int32:
        return 1


class Mid[U](Base[Send[U]]):
    pass


class Sub(Mid["A"], Base["A"]):  # tpyc: error(/Method 'get' defined by both 'Mid' and 'Base' \(bases of 'Sub'\)/)
    pass


class A:
    n: int32


def main() -> None:
    print(Sub().get())


main()
