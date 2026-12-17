# A nested def's default runs in the enclosing generic's body, where `T` is
# that generic's type parameter, not the module's function `T`.
from tpy import int32


def T() -> int32:
    return 9


def outer[T](v: T) -> int32:
    def inner(k: int32 = T()) -> int32:  # tpyc: error(/A parameter default cannot construct the type parameter `T` of `outer`/)
        return k
    return inner(1)


def main() -> None:
    print(outer(1))


main()
