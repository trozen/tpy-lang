# A call with arguments in a default naming the def's own type parameter (no
# other binding of the name) is refused; the message spells it as `T(...)`
# (BUGS.md#default-names-own-type-param-refused).


def pick[T](x: T, y: T = T(5)) -> T:  # tpyc: error(/cannot construct the call's type argument `T`; CPython evaluates `T\(\.\.\.\)`/)
    return y


def main() -> None:
    print(pick(3))


main()
