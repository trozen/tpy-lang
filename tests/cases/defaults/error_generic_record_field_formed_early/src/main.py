# A generic class type formed in an annotation before its field default is
# judged is checked once it is.
from tpy import int8


class Box[T]:
    x: T = 200

    def __init__(self) -> None:
        pass


class Holder:
    b: Box[int8]  # tpyc: error(/Integer literal 200 is outside int8 range/)

    def __init__(self) -> None:
        self.b = Box[int8]()


def main() -> None:
    print(Holder().b.x)


main()
