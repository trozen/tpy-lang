# A function body reads the module's one meaning of a name, one an import below
# the `def` gives it too: `tuple[...]`, parsed as the builtin's own form, is
# refused there as `list[...]` is.
from tpy import int32


def first() -> int32:
    t: tuple[int32, int32] = (1, 2)  # tpyc: error(/'tuple' on line 8 is read as 'builtins.tuple', but the import on line 12 binds it to 'supply.tuple'/)
    return t[0]


from supply import tuple


def main() -> None:
    print(first())


main()
