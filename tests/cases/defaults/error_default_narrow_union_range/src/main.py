# A constant default narrowed into a union's fixed-width member is checked
# against the member it lands in: int(200) is out of int8's range.
from tpy import int8


def f(x: int8 | str = int(200)) -> bool:  # tpyc: error(/Integer literal 200 is outside int8 range/)
    return isinstance(x, str)


def main() -> None:
    print(f())


main()
