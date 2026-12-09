# Only a bare `T()` constructs a type parameter's value as a default; a call
# unpacking `**` keywords is no constant.
from tpy import int32


def f[T](a: T, x: T = T(**{})) -> T:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f(int32(1)))


main()
