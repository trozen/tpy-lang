# The reason a base has no constructor without arguments names the field's own
# `@nocopy` declaration, not a base's, when the class itself is declared so.
from tpy import int32, nocopy


@nocopy
class Closing:
    xs: list[int32]

    def __del__(self) -> None:
        print("close")


class Holder:
    h: Closing


class Child(Holder):
    k: int32

    def __init__(self) -> None:  # tpyc: error(/'Closing' has '__del__' and is declared '@nocopy'/)
        self.k = 1


def main() -> None:
    print(Child().k)


main()
