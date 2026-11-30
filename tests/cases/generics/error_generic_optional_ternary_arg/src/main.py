# A generic `T | None` ternary handed straight to a parameter is refused: its
# trait form is checked per instantiation only at the result and the locals
# it lands in, and a parameter is neither
# (BUGS.md#generic-optional-ternary-unfed-position-refused).


def empty[T](o: T | None) -> bool:
    return o is None


def check[T](x: T, c: bool) -> bool:
    # the ternary at an argument position
    return empty(x if c else None)  # tpyc: error(/expr\.ifexpr/)


def main() -> None:
    print(check(1, True))


main()
