# error_marker_mro_merge_conflict with the Send class `A` defined first: both
# bases define `get`, so the class must override it (LANGUAGE_FEATURES.md
# "Multiple Inheritance (D22)").
from tpy import Send, int32


class Base[T]:
    def get(self) -> int32:
        return 1


class Mid[U](Base[Send[U]]):
    pass


class A:
    n: int32


class Sub(Mid[A], Base[A]):  # tpyc: error(/Method 'get' defined by both 'Mid' and 'Base' \(bases of 'Sub'\)/)
    pass


def main() -> None:
    print(Sub().get())


main()
