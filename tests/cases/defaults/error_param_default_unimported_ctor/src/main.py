# A parameter default calling a constructor its module does not import is
# refused with the local's text.
from tpy import int32


def g(x: int32 = int64(4)) -> None:  # tpyc: error(/'int64' requires: from tpy import int64/)
    print(x)


def main() -> None:
    g()


main()
