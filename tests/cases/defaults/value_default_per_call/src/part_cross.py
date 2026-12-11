# A call filling defaults written in another module, from a module that
# imports none of the names they read: each class is the one the default
# names where it is written.
from durs import wait


class Dur:
    def __init__(self) -> None:
        pass


def main() -> None:
    # A module class spelled like the defaults' class.
    print("cross", wait(), wait(k=2))
