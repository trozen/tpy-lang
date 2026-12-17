# A default calling the def's type parameter with `**` keywords is no
# constant: refused by its shape before any name in it resolves.
from tpy import int32


def f[T](a: T, x: T = T(**{})) -> T:  # tpyc: error(/Default parameter value must be a constant expression/)
    return x


def main() -> None:
    print(f(int32(1)))


main()
