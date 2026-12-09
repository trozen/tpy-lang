# A field's `_` takes its type from a unary operator as the analyzer types
# it; an operator refusing its operand is refused in the analyzer's words.
from tpy import uint32


class C:
    ah: _ = -uint32(5)  # tpyc: error(/Invalid operand type for unary '-': uint32/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(C().ah)


main()
