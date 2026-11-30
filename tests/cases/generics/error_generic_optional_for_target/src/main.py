# A `for` target over generic `T | None` elements is refused while its
# concrete twin compiles (BUGS.md#generic-optional-loop-target-refused).
def nones[T](xs: list[T | None]) -> int:
    n = 0
    for x in xs:  # tpyc: error(/foreach.elem_family.optional/)
        if x is None:
            n += 1
    return n


def main() -> None:
    print(nones([None, None]))


main()
