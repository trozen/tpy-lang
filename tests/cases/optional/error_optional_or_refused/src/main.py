# `a or b` over two Optionals is refused (BUGS.md#generic-optional-or-refused):
# its left operand needs the Optional's truth test, which has no one runtime
# rule yet.
from tpy import int32


def orc(a: int32 | None, b: int32 | None) -> int32 | None:
    return a or b  # tpyc: error(/binop/)


def main() -> None:
    print(orc(0, 2))


main()
