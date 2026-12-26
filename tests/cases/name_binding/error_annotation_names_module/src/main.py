# A name an import binds to a module is no type.
# A documented restriction: CPython runs it.
import helper as slice


def f(x: slice) -> None:  # tpyc: error(/'slice' is a module here, not a type/)
    print("f")


print(slice.one())
