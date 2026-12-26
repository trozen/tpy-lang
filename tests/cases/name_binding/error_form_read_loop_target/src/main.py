# `tuple[...]` is parsed as the builtin's own form; a loop above it makes the
# name a variable of the module, so the annotation is refused, not misread.
for tuple in [1, 2]:
    pass


def first(t: tuple[int, int]) -> int:  # tpyc: error(/'tuple' on line 7 is read as 'builtins.tuple', but the assignment on line 3 binds it/)
    return t[0]


def main() -> None:
    print(first((1, 2)))


main()
