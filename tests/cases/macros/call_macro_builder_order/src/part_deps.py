# A module that imports no call macro: the method a class macro adds calls
# one the class macro's module reaches through its macro_deps alone.
from sizemac import with_size


@with_size
class Rec:
    def __init__(self) -> None:
        pass


def main() -> None:
    print("through macro_deps", Rec().size())
