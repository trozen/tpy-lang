# A default at a generic slot is judged at its own type: a tuple holding a
# list is a reference type, refused as at the concrete slot
# (LANGUAGE_FEATURES "Default parameter and field values").
def k[T](y: T, x: T = ([1], 2)) -> None:  # tpyc: error(/'tuple\[list\[int32\], int32\]' is a reference type/)
    print(x)


def main() -> None:
    k(([2], 3))


main()
