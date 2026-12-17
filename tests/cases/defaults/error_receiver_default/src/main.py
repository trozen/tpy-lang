# A default on a method's receiver is refused: no call passes one, and
# Python evaluates it when it defines the method
# (BUGS.md#receiver-default-refused).
from tpy import int32


class Box:
    def get(self=None) -> int32:  # tpyc: error(/TPy does not support a default value for `self`/)
        return 7


def main() -> None:
    print(Box().get())


main()
