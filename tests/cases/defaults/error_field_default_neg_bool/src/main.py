# A field default is refused in the words a local's value gets: unary minus
# on a bool.
from tpy import int32


class R:
    z: int32 = -True  # tpyc: error(/Invalid operand type for unary '-': bool/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(R().z)


main()
