# `global T` in a generic over `T`: a type parameter's name stays bound to
# the type parameter throughout the generic, so the statement is refused
# (CPython reads the module's `T`; BUGS.md#global-names-type-param-refused).
T = 42


def go[T](x: T) -> int:
    global T  # tpyc: error(/'T' is a type parameter of 'go' here; `global T` cannot rebind it to the module's `T`/)
    return T


def main() -> None:
    print(go(1))


main()
