# A lambda parameter the annotation leaves to the value has no type to take,
# as at a generic call's `Callable[[H], int32]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Callable

from tpy import int32


def main() -> None:
    f: Callable[[_], int32] = lambda x: x + 1  # tpyc: error(/Lambda parameter types cannot be inferred without context/)
    print(f(1))


main()
