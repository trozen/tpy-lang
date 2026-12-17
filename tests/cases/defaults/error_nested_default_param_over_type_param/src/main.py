# A nested def's default reads the enclosing method's parameter `self`, which
# hides the class's type parameter `self`: refused as a local read, not as a
# type parameter's construction (LANGUAGE_FEATURES "Type parameters bind their
# names": an enclosing function's local is nearer than a type parameter).
from tpy import int32


class Box[self]:
    def __call__(self) -> int32:
        return 12

    def f(self) -> int32:
        def inner(k: int32 = self()) -> int32:  # tpyc: error(/Default parameter value 'self' must be a module-level Final constant/)
            return k
        return inner(7)


def main() -> None:
    print(Box[int32]().f())


main()
