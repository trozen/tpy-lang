# `nonlocal T` in a nested def of a generic over `T` reaches the type
# parameter, which no `nonlocal` may name (CPython: SyntaxError).
def go[T](x: T) -> int:
    def inner() -> int:
        nonlocal T  # tpyc: error(/'T' is a type parameter of 'go' here; `nonlocal T` cannot name it/)
        return 1
    return inner()


def main() -> None:
    print(go(1))


main()
