# A field default is refused in the words a local's value gets: unary minus
# on an unsigned constructor.
from tpy import uint32


class R:
    a: bool = -uint32(5)  # tpyc: error(/Invalid operand type for unary '-': uint32/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(R().a)


main()
