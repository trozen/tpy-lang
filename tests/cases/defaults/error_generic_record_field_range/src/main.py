# A generic class's field default is checked where a concrete type of the
# class is formed: 200 is no int8.
from tpy import int8


class Box[T]:
    x: T = 200

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Box[int8]().x)  # tpyc: error(/Integer literal 200 is outside int8 range/)


main()
