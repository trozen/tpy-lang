# A type parameter read as a value is refused, whatever the module binds to
# its name (CPython: the TypeVar object).
# Documented: docs/LANGUAGE_FEATURES.md "Type parameters bind their names".
from tpy import int32

T = 7


def go[T](x: T) -> int32:
    y = T  # tpyc: error(/'T' is a type parameter here, not a value/)
    return y


def main() -> None:
    print(go(1))


main()
