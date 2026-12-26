# A decorator means what the statements above it bind: the builtin, whatever
# the module binds to its name below, and through a relay of the builtins.
import part_import_below
import part_named_relay
import part_relay


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @property
    def twice(self) -> int:  # the function below does not apply
        return self.n * 2

    @staticmethod
    def seven() -> int:  # nor does the variable
        return 7

    @classmethod
    def made(cls) -> int:  # nor the class
        return 4


def property(n: int) -> int:
    return n + 1


staticmethod = 3


class classmethod:
    n: int

    def __init__(self) -> None:
        self.n = 5


def main() -> None:
    print("own:", Box(1).twice, Box.seven(), Box.made())
    print("below:", property(3), staticmethod, classmethod().n)
    part_import_below.main()
    part_relay.main()
    part_named_relay.main()


main()
