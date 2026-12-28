# The reason a base has no constructor without arguments names the field that
# would be left without a value, when that is what stops it.
from tpy import int32


class Closing:
    fd: int32

    def __del__(self) -> None:
        print("close")


class Holder:
    h: Closing


class Child(Holder):
    k: int32

    def __init__(self) -> None:  # tpyc: error(/'Closing' has '__del__' and nothing sets its field 'fd'/)
        self.k = 1


def main() -> None:
    print(Child().k)


main()
