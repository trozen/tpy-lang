# A `_` nested in a call's type argument is not deduced yet (`f[_](x)` is).
def size[T](x: T) -> int:
    return 1


def main() -> None:
    xs = [1, 2]
    print(size[list[_]](xs))  # tpyc: error(/'_' needs a value to deduce its type from, and a type nested in a call's type argument has none/)


main()
