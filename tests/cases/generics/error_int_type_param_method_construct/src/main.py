# A method default `N()` of the class's INTEGER type parameter is refused as
# a TYPE parameter's `T()` is: CPython calls the TypeVar at the def and
# raises.
from tpy import int32


class Box[N: int]:
    def m(self, y: int32 = N()) -> int32:  # tpyc: error(/A parameter default cannot construct the call's type argument `N`/)
        return y


def main() -> None:
    print(Box[3]().m())


main()
