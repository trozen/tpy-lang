# A module-level function is no type, in a quoted annotation too.
# A documented restriction: CPython never looks there and runs it.
def slice() -> int:
    return 1


def f(xs: "slice") -> None:  # tpyc: error(/'slice' is a module function here, not a type/)
    print("f")


print(slice())
