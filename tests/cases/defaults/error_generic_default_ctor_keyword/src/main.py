# A generic slot's default is analyzed as its value: a constructor keyword the
# constructor does not take is refused at the def.
from tpy import int32


def h[T](x: T = int32(bad=3)) -> T:  # tpyc: error(/'int32' got unexpected keyword argument 'bad'/)
    return x


def main() -> None:
    print(h(int32(1)))


main()
