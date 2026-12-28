# The reason a base has no constructor without arguments names the `@nocopy`
# declaration when that, not an `__init__` parameter, is what stops it.
from tpy import int32, nocopy


@nocopy
class Handle:
    xs: list[int32]


class Closing(Handle):
    def __del__(self) -> None:
        print("close")


class Holder:
    h: Closing


class Child(Holder):
    k: int32

    def __init__(self) -> None:  # tpyc: error(/'Closing' has '__del__' and its base 'Handle' is declared '@nocopy'/)
        self.k = 1


def main() -> None:
    print(Child().k)


main()
